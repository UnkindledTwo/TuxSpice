"""Fit the LDO template (`ldo.py`) to an encrypted part by running benches in LTspice.

Every bench is the part's own example circuit, run as is or with one change:
  base      as is: polarity, mode (fixed/adj/set), vout, vref, iset, soft-start,
            tdelay, en_pullup, cout, i_load
  ilim      output shorted to GND through 10 mOhm: current limit
  en        EN/_SHDN driven by a slow ramp up and down: EN thresholds
  dropout   (optional, when Vin is a simple DC source) Vin lowered near Vout: rpass
Measurements are stored next to the clone (<name>.json) so a template change can be
re-applied without re-running LTspice.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .. import config
from ..sim import spicenum
from . import bench as B
from . import ldo, roles


def _sat(x, lo, hi):
    return min(max(x, lo), hi)


def _first_cross(t, v, level, start=0.0):
    m = (t >= start) & (v >= level)
    return float(t[np.argmax(m)]) if m.any() else None


def vout_and_sense_nodes(ex: B.Example):
    """Return (vout_node, sense_node) for an LDO example, separating Kelvin sense pins."""
    chans, _ = roles.map_pins(ex.pins)
    rmap = chans.get("", {})
    power, sense = ldo.split_vout_sense(ex.pins, rmap)
    vout_n = ex.nodes[power[0] - 1] if power else ex.node("vout")
    sense_n = ex.nodes[sense[0] - 1] if sense else None
    return vout_n, sense_n


def _gnd_set(ex: B.Example):
    return {"0", (ex.node("gnd") or "0").lower()}


def _rpar_of(tok):
    """Extract Rpar=<val> from a capacitor/inductor element's token list, if present."""
    for s in tok[4:]:
        m = re.fullmatch(r"rpar\s*=\s*(.+)", s, re.IGNORECASE)
        if m:
            v = spicenum.parse(m.group(1))
            if v is not None and v > 0:
                return v
    return None


def _gnd_res(ex: B.Example, node: str):
    """Equivalent parallel resistance from `node` to ground (including C ... Rpar=...)."""
    if not node:
        return None
    gset = _gnd_set(ex)
    gs = []
    for _, t in ex.elements_on(node):
        other = t[2] if t[1].lower() == node.lower() else t[1]
        if other.lower() not in gset:
            continue
        pfx = t[0][:1].upper()
        if pfx == "R":
            v = ex.value_of(t)
            if v is not None and v > 0:
                gs.append(1.0 / v)
        elif pfx == "C":
            rpar = _rpar_of(t)
            if rpar:
                gs.append(1.0 / rpar)
    return (1.0 / sum(gs)) if gs else None


def _gnd_cap(ex: B.Example, node: str):
    """Total capacitance from `node` to ground."""
    if not node:
        return 0.0
    gset = _gnd_set(ex)
    total = 0.0
    for _, t in ex.elements_on(node, "C"):
        other = t[2] if t[1].lower() == node.lower() else t[1]
        if other.lower() in gset:
            v = ex.value_of(t)
            if v is not None and v > 0:
                total += v
    return total


def _load_current(ex: B.Example, vout_n: str, vout_abs: float):
    """Estimate steady-state load current from R and I elements on vout_n to ground."""
    if not vout_n:
        return 0.0
    gset = _gnd_set(ex)
    fb = ex.node("fb")
    fb_elems = {t[0].lower() for _, t in ex.elements_on(fb)} if fb else set()
    iload = 0.0
    for _, t in ex.elements_on(vout_n):
        other = t[2] if t[1].lower() == vout_n.lower() else t[1]
        if other.lower() not in gset:
            continue
        pfx = t[0][:1].upper()
        v = ex.value_of(t)
        if v is None:
            continue
        if pfx == "R" and v > 0 and t[0].lower() not in fb_elems:
            iload += vout_abs / v
        elif pfx == "I":
            iload += abs(v)
    return iload


def _find_dc_vin_source(ex: B.Example):
    """If Vin is driven by a simple DC voltage source (not PWL/PULSE/SINE), return (idx, tok, val)."""
    vin = ex.node("vin")
    if not vin:
        return None
    gset = _gnd_set(ex)
    for i, t in ex.elements_on(vin, "V"):
        other = t[2] if t[1].lower() == vin.lower() else t[1]
        if other.lower() not in gset or len(t) < 4:
            continue
        rest = " ".join(t[3:]).upper()
        if any(k in rest for k in ("PWL", "PULSE", "SIN", "EXP", "SFFM", "AC")):
            continue
        tok_v = t[4] if t[3].upper() == "DC" and len(t) > 4 else t[3]
        v = spicenum.parse(tok_v)
        if v is not None:
            return i, t, v
    return None


def measure_base(ex: B.Example, w: B.Waves) -> dict:
    vin_n = ex.node("vin")
    gnd_n = ex.node("gnd")
    vout_n, sense_n = vout_and_sense_nodes(ex)
    fb_n = ex.node("fb")
    set_n = ex.node("set")
    en_n = ex.node("en")
    ss_n = ex.node("ss") or ex.node("byp")
    pgfb_n = ex.node("pgfb")

    m = B.window(w)
    vg = w.v(gnd_n) if gnd_n and w.v(gnd_n) is not None else np.zeros_like(w.t)
    vin_w = (w.v(vin_n) - vg) if vin_n and w.v(vin_n) is not None else None
    vout_w = (w.v(vout_n) - vg) if vout_n and w.v(vout_n) is not None else None

    out = {}
    vin_avg = B.tavg(w.t, vin_w, m) if vin_w is not None else 0.0
    vout_avg = B.tavg(w.t, vout_w, m) if vout_w is not None else 0.0
    pol = -1 if vin_avg < -0.1 else 1
    out["polarity"] = pol
    out["vin"] = vin_avg
    out["vout"] = vout_avg

    if set_n:
        mode = "set"
    elif fb_n:
        mode = "adj"
    else:
        mode = "fixed"
    out["mode"] = mode

    if mode == "set":
        if w.v(set_n) is not None:
            vset = B.tavg(w.t, w.v(set_n) - vg, m)
            out["vset"] = vset
            rset = _gnd_res(ex, set_n)
            if rset:
                out["rset"] = rset
                out["iset"] = abs(vset) / rset
            cset = _gnd_cap(ex, set_n)
            if cset > 0:
                out["cset"] = cset
        out["vref"] = abs(vout_avg)
    elif mode == "adj":
        if w.v(fb_n) is not None:
            out["vref"] = abs(B.tavg(w.t, w.v(fb_n) - vg, m))
        else:
            out["vref"] = abs(vout_avg)
    else:
        vs_w = (w.v(sense_n) - vg) if sense_n and w.v(sense_n) is not None else vout_w
        out["vref"] = abs(B.tavg(w.t, vs_w, m)) if vs_w is not None else abs(vout_avg)

    if en_n and en_n != "0" and w.v(en_n) is not None:
        ven_avg = B.tavg(w.t, w.v(en_n) - vg, m)
        out["ven_base"] = ven_avg
        if not ex.elements_on(en_n) and abs(ven_avg) > 0.5:
            out["en_pullup"] = ven_avg

    if pgfb_n and w.v(pgfb_n) is not None:
        out["vpgfb"] = abs(B.tavg(w.t, w.v(pgfb_n) - vg, m))

    # Soft-start & delay
    vout_mag = (pol * vout_w) if vout_w is not None else None
    target = abs(vout_avg)
    t0 = None
    if ss_n and ss_n != "0" and mode != "set" and w.v(ss_n) is not None:
        vs_raw = w.v(ss_n) - vg
        vs = pol * vs_raw
        if float(vs.max()) < 0.05 < float((-vs).max()):
            vs = -vs
        ss_max = float(vs.max())
        if ss_max > 0.05:
            out["ss_max"] = ss_max
            c_ss = _gnd_cap(ex, ss_n)
            if c_ss > 0:
                lo, hi = 0.15 * ss_max, 0.5 * ss_max
                t1, t2 = _first_cross(w.t, vs, lo), _first_cross(w.t, vs, hi)
                if t1 is not None and t2 is not None and t2 > t1:
                    out["iss"] = c_ss * (hi - lo) / (t2 - t1)
                    t0 = max(t1 - lo * (t2 - t1) / (hi - lo), 0.0)
                ref_sig = (pol * (w.v(fb_n) - vg)) if (mode == "adj" and fb_n and w.v(fb_n) is not None) else vout_mag
                ref_tgt = out["vref"]
                if ref_sig is not None and ref_tgt > 0.05:
                    sel = (ref_sig > 0.1 * ref_tgt) & (ref_sig < 0.8 * ref_tgt) & (vs > 0.02)
                    if sel.sum() > 20 and float(np.ptp(vs[sel])) > 0.05 * max(ss_max, 0.1):
                        k, off = np.polyfit(vs[sel], ref_sig[sel], 1)
                        out["ss_k"], out["ss_off"] = float(k), float(-off)

    if vout_mag is not None and target > 0.05:
        t10 = _first_cross(w.t, vout_mag, 0.1 * target)
        t90 = _first_cross(w.t, vout_mag, 0.9 * target)
        if t10 is not None and t90 is not None and t90 > t10:
            out["tss"] = (t90 - t10) * 1.25
            if t0 is None:
                t0 = max(t10 - (t90 - t10) / 8, 0.0)

    if t0 is not None and vin_w is not None:
        t_uv = _first_cross(w.t, pol * vin_w, min(1.2, 0.5 * abs(vin_avg)))
        t_en = 0.0
        if en_n and en_n != "0" and w.v(en_n) is not None:
            t_en = _first_cross(w.t, np.abs(w.v(en_n) - vg), 1.0) or 0.0
        t_enable = max(t_uv or 0.0, t_en)
        td = max(t0 - t_enable, 0.0)
        if td > 1e-6:
            out["tdelay"] = td

    cout = _gnd_cap(ex, vout_n)
    if cout > 0:
        out["cout"] = cout
    iload = _load_current(ex, vout_n, target)
    if iload > 0:
        out["i_load"] = iload
    return out


def bench_ilim(ex: B.Example, base: dict):
    vout_n, _ = vout_and_sense_nodes(ex)
    if not vout_n:
        return None
    g = ex.node("gnd") or "0"
    e = ex.copy()
    e.add(f"Rclone_ilim {vout_n} {g} 10m")
    return e


def measure_ilim(e: B.Example, w: B.Waves, base: dict) -> dict:
    vout_n, _ = vout_and_sense_nodes(e)
    gnd_n = e.node("gnd")
    if not vout_n or w.v(vout_n) is None or len(w.t) < 5:
        return {}
    vg = w.v(gnd_n) if gnd_n and w.v(gnd_n) is not None else np.zeros_like(w.t)
    pol = base.get("polarity", 1)
    v_short = pol * (w.v(vout_n) - vg)
    m = B.window(w)
    i_ss = max(B.tavg(w.t, v_short, m), 0.0) / 0.01
    i_pk = max(float(np.percentile(v_short, 98)), 0.0) / 0.01
    ilim = max(i_ss, i_pk)
    return {"ilim": ilim} if ilim > 1e-4 else {}


def bench_en(ex: B.Example, base: dict, tstop: float):
    en_n = ex.node("en")
    if not en_n or en_n == "0":
        return None
    order = next((o for o, name in ex.pins if roles.role_of(name)[0] == "en"), None)
    if order is None:
        return None
    g = ex.node("gnd") or "0"
    top = -3.0 if base.get("ven_base", 1.0) < -0.1 else 3.0
    e = ex.copy()
    e.replace_node_at_pin(order, "clone_en")
    e.add(f"Vclone_en clone_en {g} PWL(0 0 {tstop / 2:.6g} {top:.6g} {tstop:.6g} 0)")
    return e


def measure_en(e: B.Example, w: B.Waves, base: dict, tstop: float) -> dict:
    vout_n, _ = vout_and_sense_nodes(e)
    gnd_n = e.node("gnd")
    if not vout_n or w.v(vout_n) is None or len(w.t) < 10:
        return {}
    vg = w.v(gnd_n) if gnd_n and w.v(gnd_n) is not None else np.zeros_like(w.t)
    pol = base.get("polarity", 1)
    vout_mag = pol * (w.v(vout_n) - vg)
    target = abs(base.get("vout", 0.0))
    if target < 0.05:
        return {}
    thr = 0.5 * target
    on_mask = vout_mag >= thr
    if not on_mask.any():
        return {}
    idx = np.nonzero(on_mask)[0]
    t_rise = float(w.t[idx[0]])
    t_fall = float(w.t[idx[-1]])
    tdelay = base.get("tdelay", 0.0)
    ramp = lambda t: 3.0 * (t / (tstop / 2) if t < tstop / 2 else max(tstop - t, 0.0) / (tstop / 2))
    r = ramp(max(t_rise - tdelay, 0.0))
    if not (0.15 <= r <= 2.6):
        return {}
    out = {"ven_r": r}
    if t_fall > tstop / 2:
        f = ramp(t_fall)
        if 0.05 <= f <= r:
            out["ven_f"] = f
    return out


def bench_dropout(ex: B.Example, base: dict):
    """Lower DC Vin to just above Vout to measure pass-element dropout resistance."""
    hit = _find_dc_vin_source(ex)
    vout_abs = abs(base.get("vout", 0.0))
    if hit is None or vout_abs < 0.2:
        return None
    idx, tok, val = hit
    pol = base.get("polarity", 1)
    # Drive Vin just above nominal Vout so the LDO is in dropout
    v_test = pol * (vout_abs + 0.05)
    # Preserve polarity of the voltage source pins
    if val < 0 and v_test > 0 or val > 0 and v_test < 0:
        v_test = -v_test
    e = ex.copy()
    t = list(tok)
    if t[3].upper() == "DC" and len(t) > 4:
        t[4] = f"{v_test:.6g}"
    else:
        t[3] = f"{v_test:.6g}"
    e.lines[idx] = " ".join(t)
    return e


def measure_dropout(e: B.Example, w: B.Waves, base: dict) -> dict:
    vin_n = e.node("vin")
    vout_n, _ = vout_and_sense_nodes(e)
    gnd_n = e.node("gnd")
    if not vin_n or not vout_n or w.v(vin_n) is None or w.v(vout_n) is None or len(w.t) < 5:
        return {}
    vg = w.v(gnd_n) if gnd_n and w.v(gnd_n) is not None else np.zeros_like(w.t)
    pol = base.get("polarity", 1)
    m = B.window(w)
    vin_m = pol * B.tavg(w.t, w.v(vin_n) - vg, m)
    vout_m = pol * B.tavg(w.t, w.v(vout_n) - vg, m)
    vdo = vin_m - vout_m
    if vdo <= 0.005 or vout_m < 0.1:
        return {}
    i_do = _load_current(e, vout_n, vout_m)
    if i_do < 1e-4:
        return {}
    rpass = _sat(max(vdo - 0.02, 0.005) / i_do, 0.01, 50.0)
    return {"vdo": vdo, "i_do": i_do, "rpass": rpass}


def params_from(meas: dict, pins) -> ldo.Params:
    """Build `ldo.Params` from stored bench measurements."""
    base = meas.get("base", {})
    p = ldo.Params()
    p.mode = base.get("mode", "fixed")
    p.polarity = int(base.get("polarity", 1))
    if base.get("vref"):
        p.vref = float(base["vref"])
    if base.get("iset"):
        p.iset = _sat(float(base["iset"]), 1e-7, 1e-1)

    i_load = float(base.get("i_load") or 0.0)
    ilim_m = meas.get("ilim", {}).get("ilim")
    if ilim_m and ilim_m >= max(i_load * 1.05, 1e-3):
        p.ilim = float(ilim_m)
    else:
        p.ilim = max(i_load * 1.5, 0.2)

    # Dropout parameters, guaranteed not to starve the base operating point
    do = meas.get("dropout", {})
    if do.get("rpass"):
        p.rpass = float(do["rpass"])
        p.vdo0 = 0.02
    else:
        p.vdo0 = 0.05
        p.rpass = _sat(0.2 / max(p.ilim, 0.1), 0.02, 5.0)

    vin_abs = abs(base.get("vin") or 0.0)
    vout_abs = abs(base.get("vout") or 0.0)
    headroom = max(vin_abs - vout_abs, 0.0)
    if headroom > 0.05 and i_load > 1e-4:
        max_vdo = 0.7 * headroom
        if p.vdo0 + i_load * p.rpass > max_vdo:
            p.vdo0 = min(p.vdo0, 0.2 * max_vdo)
            p.rpass = max((max_vdo - p.vdo0) / i_load, 0.005)

    # UVLO safely below base Vin
    if vin_abs > 0.2:
        p.vuv_r = min(p.vuv_r, 0.6 * vin_abs)
        p.vuv_f = min(p.vuv_f, 0.85 * p.vuv_r)

    # Soft-start & delay
    p.iss = float(base.get("iss") or 0.0)
    for k in ("ss_max", "ss_k", "ss_off", "tss", "tdelay"):
        if k in base:
            setattr(p, k, float(base[k]))
    p.ss_k = _sat(p.ss_k, 0.2, 5.0)
    # In mode="set", C_set handles soft-start; if it charges much faster than R_set*C_set,
    # model the internal fast-start-up current source (e.g. LT3045, LT3094).
    if p.mode == "set":
        p.tdelay = 0.0
        rset = float(base.get("rset") or 0.0)
        cset = float(base.get("cset") or 0.0)
        tss = float(base.get("tss") or 0.0)
        vset = abs(float(base.get("vset") or 0.0))
        if rset > 0 and cset > 0 and tss > 0 and vset > 0.1 and tss < 0.3 * rset * cset:
            p.ifast = _sat(max(cset * vset / tss - p.iset, 0.0), 0.0, 0.05)

    # Enable
    en = meas.get("en", {})
    if "ven_r" in en:
        p.ven_r = float(en["ven_r"])
        p.ven_f = float(en.get("ven_f", p.ven_r * 0.9))
    p.en_pullup = float(base.get("en_pullup") or 0.0)

    if base.get("vpgfb"):
        p.pg_vref = _sat(0.85 * float(base["vpgfb"]), 0.05, 5.0)

    return p


def characterize(part, asc: Path, tstop=None, log=print, max_workers=4, timeout=180) -> dict:
    """Run LDO benches for `part` on example `asc`; returns measurements dict."""
    ex = B.load_example(asc, part.subckt, part.pins)
    if ex is None:
        raise ValueError(f"{part.subckt} not found in {asc.name}")
    tstop = tstop or ex.tran_stop()
    meas = {"example": str(asc), "subckt": part.subckt}
    w = B.run_lt(ex, timeout=timeout)
    if not w.ok:
        raise RuntimeError(f"LTspice failed on {asc.name}: {w.log[-300:]}")
    base = measure_base(ex, w)
    meas["base"] = base
    log(f"  base: {json.dumps({k: (round(v, 6) if isinstance(v, float) else v) for k, v in base.items()})}")

    jobs = {}
    e = bench_ilim(ex, base)
    if e:
        jobs["ilim"] = e
    e = bench_en(ex, base, tstop)
    if e:
        jobs["en"] = e
    e = bench_dropout(ex, base)
    if e:
        jobs["dropout"] = e

    if max_workers > 1 and len(jobs) > 1:
        with ThreadPoolExecutor(min(max_workers, len(jobs))) as pool:
            res = dict(zip(jobs, pool.map(lambda b: B.run_lt(b, timeout=timeout), jobs.values())))
    else:
        res = {k: B.run_lt(b, timeout=timeout) for k, b in jobs.items()}

    for k, e in jobs.items():
        w2 = res[k]
        if not w2.ok:
            log(f"  {k}: LTspice failed")
            continue
        if k == "ilim":
            meas[k] = measure_ilim(e, w2, base)
        elif k == "en":
            meas[k] = measure_en(e, w2, base, tstop)
        elif k == "dropout":
            meas[k] = measure_dropout(e, w2, base)
        log(f"  {k}: {meas[k]}")
    return meas


def write_clone(part, meas, dest: Path | None = None) -> Path:
    prm = params_from(meas, part.pins)
    name = part.subckt.split()[0]
    dest = dest or config.CLONE_DIR / part.model_file
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(ldo.subckt(name, part.pins, prm))
    dest.with_suffix(dest.suffix + ".json").write_text(json.dumps(
        {"measurements": meas, "params": prm.to_json()}, indent=1, default=float))
    return dest
