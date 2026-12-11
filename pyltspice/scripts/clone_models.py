#!/usr/bin/env python3
"""Batch-generate and verify behavioural clones of encrypted ADI models.

Runs inventory -> fit (LTspice under Wine) -> compare (ngspice) in parallel,
resuming from an existing TSV table and saving overlay PNGs for failures.
"""
import argparse
import json
import os
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Set memory cap before importing runner/sim if requested via --mem (parsed early)
for i, a in enumerate(sys.argv[1:]):
    if a == "--mem" and i + 2 < len(sys.argv):
        os.environ["PYLTSPICE_NGSPICE_MEM"] = sys.argv[i + 2]
    elif a.startswith("--mem="):
        os.environ["PYLTSPICE_NGSPICE_MEM"] = a.split("=", 1)[1]

from pyltspice import config
from pyltspice.clonegen import bench as B
from pyltspice.clonegen import (
    boost, fit, fit_boost, fit_ldo, fit_opamp, fit_switch,
    inventory, ltspice, opamp, report, roles, switch,
)

HEADER = ("part\tmodel_file\texample\tstatus\tvout_lt\tvout_tux\tvout_err_pct\t"
          "fsw_lt\tfsw_tux\tfsw_err_pct\ttux_s\tnote\n")


_NON_BUCK_RX = re.compile(r"\b(adaq|charger|led|tec)\b|(?<!non-)isolated", re.I)


def is_monolithic_buck(part: inventory.Part) -> bool:
    if part.family != "buck" or not part.pins or not part.examples or not part.subckt.strip():
        return False
    chans, _ = roles.map_pins(part.pins)
    # Single-channel monolithic switcher: has VIN and SW (not external-FET TG/BG)
    if list(chans.keys()) != [""]:
        return False
    r = chans[""]
    return bool(r.get("vin") and r.get("sw") and not r.get("tg") and not r.get("bg"))


def is_umodule_buck(part: inventory.Part) -> bool:
    if part.family != "buck" or not part.pins or not part.examples or not part.subckt.strip():
        return False
    if _NON_BUCK_RX.search(part.description or ""):
        return False
    chans, _ = roles.map_pins(part.pins)
    if list(chans.keys()) != [""]:
        return False
    r = chans[""]
    return bool(r.get("vin") and r.get("vout") and not r.get("tg") and not r.get("bg"))


def is_single_ldo(part: inventory.Part) -> bool:
    if part.family != "ldo" or not part.pins or not part.examples or not part.subckt.strip():
        return False
    chans, _ = roles.map_pins(part.pins)
    if list(chans.keys()) != [""]:
        return False
    r = chans[""]
    if r.get("sw") or r.get("tg") or r.get("bg"):
        return False
    return bool(r.get("vin") and r.get("vout"))


def is_monolithic_boost(part: inventory.Part) -> bool:
    if part.family != "boost" or not part.pins or not part.examples or not part.subckt.strip():
        return False
    chans, _ = boost.map_pins(part.pins)
    if list(chans.keys()) != [""]:
        return False
    r = chans[""]
    return bool((r.get("vin") or r.get("intvcc")) and r.get("sw") and not r.get("tg") and not r.get("bg"))


def _fmt(v, spec=".4g"):
    return "" if v is None else format(v, spec)


def _out_node(ex: B.Example):
    sw = ex.node("sw")
    if not sw:
        return None
    l = [t for _, t in ex.elements_on(sw, "L")]
    if not l:
        return None
    t = l[0]
    return t[2] if t[1].lower() == sw.lower() else t[1]


def process_part(part: inventory.Part, args) -> str:
    name = part.subckt.split()[0]
    asc = config.EXAMPLES_DIR / part.examples[0]
    ex_rel = part.examples[0]
    clone_path = config.CLONE_DIR / part.model_file
    json_path = clone_path.with_suffix(clone_path.suffix + ".json")

    def row(status, v_lt=None, v_tx=None, verr=None, f_lt=None, f_tx=None, ferr=None, tx_s=None, note=""):
        note = " ".join(str(note).split())[:200]
        return "\t".join([
            name, part.model_file, ex_rel, status,
            _fmt(v_lt, ".4f"), _fmt(v_tx, ".4f"), _fmt(verr, ".2f"),
            _fmt(f_lt, ".4g"), _fmt(f_tx, ".4g"), _fmt(ferr, ".2f"),
            _fmt(tx_s, ".2f"), note,
        ]) + "\n"

    try:
        is_opamp = args.family == "opamp" or part.family == "opamp"
        if is_opamp:
            if args.refit and json_path.exists():
                meas = json.loads(json_path.read_text())
                fit_opamp.write_opamp_clone(part, meas)
            else:
                fit_opamp.fit_opamp(part, timeout=args.timeout)
            cmp = fit_opamp.compare_opamp(part, asc=asc, timeout=args.timeout)
            err = cmp.get("rel_rms_err")
            err_pct = err * 100.0 if err is not None else None
            tx_s = cmp.get("tux_s")
            if cmp.get("ok") and err_pct is not None and err_pct <= args.vout_tol:
                return row("OK", verr=err_pct, tx_s=tx_s), None
            return row("FAIL_FIT", verr=err_pct, tx_s=tx_s, note=cmp.get("note", "")), None

        is_switch = args.family == "switch" or part.family == "switch"
        if is_switch:
            if args.refit and json_path.exists():
                meas = json.loads(json_path.read_text())
                fit_switch.write_switch_clone(part, meas)
            else:
                fit_switch.fit_switch(part, timeout=args.timeout)
            cmp = fit_switch.compare_switch(part, asc=asc, timeout=args.timeout)
            err = cmp.get("max_rel_rmse")
            err_pct = err * 100.0 if err is not None else None
            tx_s = cmp.get("tux_s")
            if cmp.get("ok") and err_pct is not None and err_pct <= args.vout_tol:
                return row("OK", verr=err_pct, tx_s=tx_s), None
            return row("FAIL_FIT", verr=err_pct, tx_s=tx_s, note=cmp.get("note", "")), None

        ex = B.load_example(asc, part.subckt, part.pins)
        if ex is None:
            return row("SKIP", note="subckt not found in example")
        tstop = ex.tran_stop()
        if tstop is None:
            return row("SKIP", note="no .tran in example")

        is_boost = args.family == "boost" or part.family == "boost"
        if is_boost:
            bex = fit_boost.load_example(asc, part.subckt, part.pins)
            if bex is None:
                return row("SKIP", note="subckt not found in example")
            if args.refit and json_path.exists():
                meas = json.loads(json_path.read_text())["measurements"]
            else:
                inner = 4 if args.jobs == 1 else 1
                meas = fit_boost.characterize(part, asc, tstop=tstop, log=lambda *_: None,
                                              max_workers=inner, timeout=args.timeout)
            fit_boost.write_clone(part, meas)
            tx = fit_boost.run_tux(bex, timeout=args.timeout)
            if not tx.ok or len(tx.t) < 10:
                return row("FAIL_SIM", meas.get("base", {}).get("vout"), None, None,
                           meas.get("base", {}).get("fsw"), None, None, tx.seconds,
                           note="ngspice failed or empty")
            base = meas.get("base", {})
            out_n = fit_boost._out_node(bex)
            sw = bex.node("sw")
            m = B.window(tx)
            v_lt = base.get("vout")
            v_tx = B.tavg(tx.t, tx.v(out_n), m) if out_n and tx.v(out_n) is not None else None
            f_lt = base.get("fsw") or 0.0
            f_tx = fit_boost.switching_freq_boost(tx, sw, out_n) if sw else 0.0
            verr = (100.0 * abs(v_tx - v_lt) / max(abs(v_lt), 0.1)) if (v_lt is not None and v_tx is not None) else None
            ferr = (100.0 * abs(f_tx - f_lt) / f_lt) if f_lt > 0 else None
            ok_v = verr is None or verr <= args.vout_tol or (v_lt is not None and abs(v_tx - v_lt) <= 0.05)
            ok_f = ferr is None or ferr <= args.fsw_tol or f_tx == 0.0
            status = "OK" if (ok_v and ok_f) else "FAIL_FIT"
            note = (("" if ok_v else f"Vout err {verr:.1f}% ") + ("" if ok_f else f"fsw err {ferr:.1f}%")).strip()
            return row(status, v_lt, v_tx, verr, f_lt, f_tx, ferr, tx.seconds, note)

        is_ldo = args.family == "ldo" or (part.family == "ldo" and not ex.node("sw"))
        if is_ldo:
            out_n, _ = fit_ldo.vout_and_sense_nodes(ex)
            if not out_n:
                return row("SKIP", note="no VOUT pin")
            if args.refit and json_path.exists():
                meas = json.loads(json_path.read_text())["measurements"]
            else:
                inner = 4 if args.jobs == 1 else 1
                meas = fit_ldo.characterize(part, asc, tstop=tstop, log=lambda *_: None,
                                            max_workers=inner, timeout=args.timeout)
            fit_ldo.write_clone(part, meas)
            tx = B.run_tux(ex, timeout=args.timeout)
            if not tx.ok or len(tx.t) < 10:
                return row("FAIL_SIM", meas.get("base", {}).get("vout"), None, None,
                           None, None, None, tx.seconds, note="ngspice failed or empty")
            base = meas.get("base", {})
            m = B.window(tx)
            gnd_n = ex.node("gnd")
            vg = tx.v(gnd_n) if gnd_n and tx.v(gnd_n) is not None else 0.0
            v_lt = base.get("vout")
            v_tx = B.tavg(tx.t, tx.v(out_n) - vg, m) if tx.v(out_n) is not None else None
            verr = None
            if v_lt is not None and v_tx is not None:
                verr = 100.0 * abs(v_tx - v_lt) / max(abs(v_lt), 0.1)
            ok_v = verr is None or verr <= args.vout_tol or (v_lt is not None and abs(v_tx - v_lt) <= 0.05)
            status = "OK" if ok_v else "FAIL_FIT"
            note = "" if ok_v else f"Vout err {verr:.1f}%"
            plot_job = None
            if (status != "OK" or args.always_png) and args.png_dir:
                lt = B.run_lt(ex, timeout=args.timeout)
                if lt.ok:
                    sigs = [s for s in (
                        f"V({out_n})",
                        f"V({ex.node('vin')})" if ex.node("vin") else None,
                        f"V({ex.node('set')})" if ex.node("set") else None,
                        f"V({ex.node('fb')})" if ex.node("fb") else None,
                    ) if s]
                    plot_job = (lt, tx, sigs, args.png_dir / f"{name}.png", name)
            return row(status, v_lt, v_tx, verr, None, None, None, tx.seconds, note), plot_job

        sw = ex.node("sw")
        has_ext_l = bool(sw and ex.inductor_on(sw) is not None)
        if not has_ext_l and not ex.node("vout"):
            return row("SKIP", note="no external inductor on SW and no VOUT")

        if args.refit and json_path.exists():
            meas = json.loads(json_path.read_text())["measurements"]
        else:
            # Cap nested bench workers when outer pool is already parallel
            inner = 4 if args.jobs == 1 else 1
            meas = fit.characterize(part, asc, tstop=tstop, log=lambda *_: None,
                                    max_workers=inner, timeout=args.timeout)
        fit.write_clone(part, meas)

        # Verify in ngspice
        tx = B.run_tux(ex, timeout=args.timeout)
        if not tx.ok or len(tx.t) < 10:
            return row("FAIL_SIM", meas.get("base", {}).get("vout"), None, None,
                       meas.get("base", {}).get("fsw"), None, None, tx.seconds,
                       note="ngspice failed or empty")

        base = meas.get("base", {})
        sw, vin = ex.node("sw"), ex.node("vin")
        out_n = _out_node(ex) or ex.node("vout")
        m = B.window(tx)
        v_lt = base.get("vout")
        v_tx = B.tavg(tx.t, tx.v(out_n), m) if out_n and tx.v(out_n) is not None else None
        f_lt = base.get("fsw") or 0.0
        f_tx = B.switching_freq(tx, sw, vin) if sw and vin else 0.0
        if f_tx == 0.0:
            f_tx = B.switching_freq_iv(tx, ex.vin_source(), vout=out_n)

        verr = None
        if v_lt is not None and v_tx is not None:
            denom = max(abs(v_lt), 0.1)
            verr = 100.0 * abs(v_tx - v_lt) / denom
        ferr = (100.0 * abs(f_tx - f_lt) / f_lt) if f_lt > 0 else None

        ok_v = verr is None or verr <= args.vout_tol or (v_lt is not None and abs(v_tx - v_lt) <= 0.05)
        ok_f = ferr is None or ferr <= args.fsw_tol
        status = "OK" if (ok_v and ok_f) else "FAIL_FIT"
        note = ""
        if not ok_v:
            note += f"Vout err {verr:.1f}% "
        if not ok_f:
            note += f"fsw err {ferr:.1f}% "

        plot_job = None
        if (status != "OK" or args.always_png) and args.png_dir:
            lt = B.run_lt(ex, timeout=args.timeout)
            if lt.ok:
                il = ex.inductor_on(sw) if sw else None
                vsrc = ex.vin_source()
                sigs = [s for s in (
                    f"V({out_n})" if out_n else None,
                    f"I({il})" if il else (f"I({vsrc})" if vsrc else None),
                    f"V({ex.node('fb')})" if ex.node("fb") else None,
                    f"V({sw})" if sw else None,
                ) if s]
                plot_job = (lt, tx, sigs, args.png_dir / f"{name}.png", name)

        return row(status, v_lt, v_tx, verr, f_lt, f_tx, ferr, tx.seconds, note.strip()), plot_job
    except Exception as exc:
        return row("ERROR", note=f"{type(exc).__name__}: {exc}"), None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--family", default="buck", help="part family to clone (default: buck)")
    ap.add_argument("--parts", nargs="*", help="specific subckt/part names to run")
    ap.add_argument("--limit", type=int, default=0, help="max number of parts to process")
    ap.add_argument("--out", type=Path, required=True, help="resumable output TSV path")
    ap.add_argument("--inventory", type=Path, default=Path("../work/clone_inventory.json"))
    ap.add_argument("--png-dir", type=Path, default=Path("../work/clone_fail_pngs"))
    ap.add_argument("--always-png", action="store_true", help="save overlay PNGs for passing parts too")
    ap.add_argument("--jobs", type=int, default=4, help="parallel workers (default: 4)")
    ap.add_argument("--mem", type=float, default=1.5, help="ngspice memory cap per job in GB")
    ap.add_argument("--timeout", type=int, default=60, help="per-sim timeout in seconds")
    ap.add_argument("--vout-tol", type=float, default=5.0, help="max Vout error %% for OK")
    ap.add_argument("--fsw-tol", type=float, default=10.0, help="max fsw error %% for OK")
    ap.add_argument("--refit", action="store_true", help="reuse existing .json measurements")
    ap.add_argument("--force", action="store_true", help="re-run parts already in --out")
    args = ap.parse_args()

    os.environ["PYLTSPICE_NGSPICE_MEM"] = str(args.mem)
    if not args.refit:
        ltspice.ensure_prefix()

    if args.inventory.exists():
        parts = inventory.load(args.inventory)
    else:
        parts = inventory.build()
        args.inventory.parent.mkdir(parents=True, exist_ok=True)
        inventory.save(parts, args.inventory)

    if args.parts:
        want = {p.lower() for p in args.parts}
        todo = [p for p in parts if (p.subckt.strip() and p.subckt.split()[0].lower() in want)
                or Path(p.model_file).stem.lower() in want]
    elif args.family == "buck":
        todo = [p for p in parts if is_monolithic_buck(p) or is_umodule_buck(p)]
    elif args.family == "ldo":
        todo = [p for p in parts if is_single_ldo(p)]
    elif args.family == "boost":
        todo = [p for p in parts if is_monolithic_boost(p)]
    elif args.family == "opamp":
        todo = [p for p in parts if p.family == "opamp" and p.examples and p.subckt.strip()
                and opamp.is_supported_opamp(p.pins)]
    elif args.family == "switch":
        todo = [p for p in parts if switch.is_analog_switch(p) and p.examples and p.subckt.strip()]
    else:
        todo = [p for p in parts if p.family == args.family and p.examples and p.subckt.strip()]

    done = set()
    if args.out.exists() and not args.force:
        for line in args.out.read_text().splitlines()[1:]:
            if line.strip():
                done.add(line.split("\t", 1)[0])
        todo = [p for p in todo if p.subckt.split()[0] not in done]

    if args.limit > 0:
        todo = todo[:args.limit]

    print(f"Queue: {len(todo)} parts (already done: {len(done)}, jobs: {args.jobs}, mem: {args.mem} GB)", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if not args.out.exists() or args.force:
        args.out.write_text(HEADER)

    lock = threading.Lock()
    counts = {}

    def finish(res):
        line, plot_job = res if isinstance(res, tuple) else (res, None)
        if plot_job is not None:
            args.png_dir.mkdir(parents=True, exist_ok=True)
            report.plot_compare(*plot_job)
        status = line.split("\t")[3]
        with lock:
            counts[status] = counts.get(status, 0) + 1
            with open(args.out, "a") as f:
                f.write(line)
            cols = line.rstrip("\r\n").split("\t")
            print(f"[{sum(counts.values())}/{len(todo)}] {cols[0]:14s} {cols[3]:8s} "
                  f"Vout={cols[4]}/{cols[5]} ({cols[6]}%) fsw={cols[7]}/{cols[8]} ({cols[9]}%) "
                  f"{cols[10]}s {cols[11]}", flush=True)

    if args.jobs <= 1:
        for p in todo:
            finish(process_part(p, args))
    else:
        with ThreadPoolExecutor(args.jobs) as pool:
            futs = [pool.submit(process_part, p, args) for p in todo]
            for fut in as_completed(futs):
                finish(fut.result())

    print("Summary:", counts, flush=True)


if __name__ == "__main__":
    main()
