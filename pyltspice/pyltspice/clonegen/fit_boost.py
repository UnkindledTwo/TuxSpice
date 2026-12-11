"""Fit the step-up (boost) template (`boost.py`) to an encrypted part by running benches in LTspice.

Every bench is the part's own example circuit, run as is or with one change:
  base      as is: FB/VOUT regulation point, switching frequency, RT voltage, soft-start,
            start-up delay, INTVCC, switch resistances, sync vs. external diode, VIN, L, Cout
  rt        RT resistor x1.5: frequency law f = k*I(RT)^p
  overload  OUT clamped to max(Vin + 0.5, 0.75 * Vout_nom) via ideal diode + V source:
            peak low-side switch current limit (never shorts OUT to 0 on a boost!)
  light     load x50 lighter: burst-mode peak current (or none)
  en        EN/_SHDN/_SD driven by a slow ramp up and down: EN thresholds & polarity
  loop      +50% output load step (for internally compensated parts): closed-loop bandwidth
The measurements are stored next to the clone (<name>.json) so a template change can be
re-applied without running LTspice again.
"""
import json
import math
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .. import config
from . import bench as B
from . import boost, ltspice


def _first_cross(t, v, level, start=0.0):
    m = (t >= start) & (v >= level)
    return float(t[np.argmax(m)]) if m.any() else None


def _sat(x, lo, hi):
    return min(max(x, lo), hi)


def load_example(asc: Path, subckt: str, pins) -> B.Example | None:
    """Load example and enrich chan_nodes with boost-specific pin aliases and VIN fallback."""
    ex = B.load_example(asc, subckt, pins)
    if ex is None:
        return None
    chans, _ = boost.map_pins(pins)
    for ch, rmap in chans.items():
        ex.chan_nodes[ch] = {r: ex.nodes[o[0] - 1] for r, o in rmap.items()}
    shared = ex.chan_nodes.setdefault("", {})
    if "vin" not in shared and "intvcc" in shared:
        shared["vin"] = shared["intvcc"]
    return ex


def _out_node(ex: B.Example, ch=""):
    """Output node of a boost: cathode of external diode D(SW, OUT) if present, else VOUT pin."""
    sw = ex.node("sw", ch)
    if sw:
        diodes = ex.elements_on(sw, "D")
        for _, t in diodes:
            if t[1].lower() == sw.lower():
                return t[2]
    vout = ex.node("vout", ch)
    if vout and vout != "0":
        return vout
    if sw:
        diodes = ex.elements_on(sw, "D")
        if diodes:
            t = diodes[0][1]
            return t[2] if t[1].lower() == sw.lower() else t[1]
    return None


def _has_ext_diode(ex: B.Example, sw: str | None) -> bool:
    if not sw:
        return False
    return any(t[0][:1].upper() == "D" and t[1].lower() == sw.lower()
               for _, t in ex.elements_on(sw, "D"))


def _inductor_info(ex: B.Example, sw: str | None):
    """Return (name, inductance_H, sign) for the boost inductor on SW; sign*I(L) flows into SW."""
    if not sw:
        return None, None, 1.0
    hits = ex.elements_on(sw, "L")
    if not hits:
        return None, None, 1.0
    tok = hits[0][1]
    sign = 1.0 if tok[2].lower() == sw.lower() else -1.0
    return tok[0], ex.value_of(tok), sign


def _saves(ex: B.Example):
    """Signals to save: bench.saves(ex) plus V(out) for external-diode boosts."""
    names = list(B.saves(ex))
    out = _out_node(ex)
    if out and out != "0":
        vout_name = f"V({out})"
        if vout_name.lower() not in {n.lower() for n in names}:
            names.append(vout_name)
    return names


def run_lt(ex: B.Example, timeout=300) -> B.Waves:
    """Run `ex` in LTspice, saving V(out) even on external-diode boosts."""
    names = _saves(ex)
    e = ex.copy()
    existing = "\n".join(e.lines).lower()
    prefixes = {l.split()[0][:1].upper() for l in e.lines if l.strip() and not l.lstrip().startswith(("*", "."))}
    for pfx, lib in B._STD_LIBS:
        if pfx in prefixes and lib not in existing:
            e.add(f".lib {lib}")
    e.add(".save " + " ".join(names))
    r = ltspice.run(B.ltspice_ascii(e.text), name=ex.path.stem, timeout=timeout)
    return B._waves(r.plot("tran"), names, r.ok, r.log, r.seconds)


def run_tux(ex: B.Example, timeout=300) -> B.Waves:
    """Run `ex` in ngspice (TuxSpice), returning V(out) even on external-diode boosts."""
    from ..sim.runner import Cancelled, Simulator
    from ..sim.vectors import lt_name
    names = _saves(ex)
    ltspice.RUN_DIR.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="tux-", dir=ltspice.RUN_DIR))
    t0 = time.monotonic()
    try:
        sim = Simulator(ex.text, d / ex.path.stem, [ex.path.parent])
        timer = threading.Timer(timeout, sim.cancel)
        timer.start()
        try:
            r = sim.run()
        except Cancelled:
            return B.Waves(np.zeros(0), {}, False, f"timeout after {timeout}s", time.monotonic() - t0)
        finally:
            timer.cancel()
        p = next((p for p in r.plots if p.analysis == "tran"), None)
        if p is not None:
            for v in p.variables:
                v.name = lt_name(v.name) or v.name
        return B._waves(p, names, r.ok, r.log, time.monotonic() - t0)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _schmitt_edges(t, v, lo, hi):
    """Rising edges with Schmitt hysteresis (must drop <= lo before next crossing >= hi)."""
    high = False
    ed = []
    for k in range(len(v)):
        if not high and v[k] >= hi:
            if k > 0 and v[k] != v[k - 1]:
                ed.append(t[k - 1] + (hi - v[k - 1]) * (t[k] - t[k - 1]) / (v[k] - v[k - 1]))
            else:
                ed.append(t[k])
            high = True
        elif high and v[k] <= lo:
            high = False
    return np.asarray(ed, dtype=float)


def switching_freq_boost(w: B.Waves, sw, vout, frac=0.2) -> float:
    """Boost switching frequency via Schmitt-trigger 0.2*Vsw_hi -> 0.8*Vsw_hi.

    Uses Vsw_hi = max(Vout, percentile(Vsw, 98)) to reject DCM LC ringing around Vin.
    """
    if len(w.t) < 5:
        return 0.0
    m = B.window(w, frac)
    vs = w.v(sw)
    vo = w.v(vout) if vout else None
    if vs is None or m.sum() < 5:
        return 0.0
    t_m, vs_m = w.t[m], vs[m]
    vout_med = float(np.median(vo[m])) if vo is not None else 0.0
    vsw_hi = max(vout_med, float(np.percentile(vs_m, 98)))
    if vsw_hi <= 1e-3:
        return 0.0
    ed = _schmitt_edges(t_m, vs_m, 0.2 * vsw_hi, 0.8 * vsw_hi)
    if len(ed) < 3:
        ed = B.edges(t_m, vs_m, 0.5 * vsw_hi)
    if len(ed) < 3:
        return 0.0
    return float(1 / np.median(np.diff(ed)))


def _ron_boost(w: B.Waves, sw, vout, il, sign=1.0):
    """(low-side, high-side) resistance and whether the off-time rectifier looks like a diode."""
    v_sw = w.v(sw)
    v_out = w.v(vout) if vout else None
    i_raw = w(f"I({il})") if il else None
    if v_sw is None or v_out is None or i_raw is None:
        return None, None, False
    m = B.window(w, 0.3)
    if m.sum() < 5:
        return None, None, False
    v_sw, v_out, i = v_sw[m], v_out[m], sign * i_raw[m]
    vsw_hi = max(float(np.median(v_out)), float(np.percentile(v_sw, 98)), 1e-3)
    big = i > 0.3 * max(float(i.max()), 1e-6)
    ls = big & (v_sw < 0.25 * vsw_hi) & (v_sw > -0.2)
    hs = big & (v_sw > 0.75 * v_out)
    r_ls = float(np.median(v_sw[ls] / i[ls])) if ls.sum() > 5 else None
    r_hs = float(np.median((v_sw[hs] - v_out[hs]) / i[hs])) if hs.sum() > 5 else None
    diode = bool(hs.sum() > 5 and float(np.median(v_sw[hs] - v_out[hs])) > 0.25)
    return r_ls, r_hs, diode


def measure_base(ex: B.Example, w: B.Waves, ch="") -> dict:
    n = lambda r: ex.node(r, ch)
    sw, vin, fb, ss, rt = n("sw"), n("vin"), n("fb"), n("ss"), n("rt")
    on = _out_node(ex, ch)
    out = {}
    m = B.window(w)
    il, l_val, il_sign = _inductor_info(ex, sw)
    out["il"] = il
    out["il_sign"] = il_sign
    if l_val:
        out["l_val"] = l_val
    if vin and (v_in := w.v(vin)) is not None:
        out["vin"] = B.tavg(w.t, v_in, m)
    vfb = w.v(fb) if fb else None
    if vfb is not None:
        out["vref"] = B.tavg(w.t, vfb, m)
    elif n("vout") and (vv := w.v(n("vout"))) is not None:
        out["vout_fixed"] = B.tavg(w.t, vv, m)
    out["fsw"] = switching_freq_boost(w, sw, on)
    if rt and rt != "0" and (vrt := w.v(rt)) is not None:
        out["rt_v"] = B.tavg(w.t, vrt, m)
        r = ex.gnd_of(rt, "R")
        if r:
            out["rt_r"] = r
            out["rt_i"] = out["rt_v"] / r
    icc = n("intvcc")
    if icc and icc != vin and (vicc := w.v(icc)) is not None:
        out["vintvcc"] = B.tavg(w.t, vicc, m)
    if n("ith") and (vith := w.v(n("ith"))) is not None:
        out["vith"] = B.tavg(w.t, vith, m)
    en = n("en")
    if en and (ven := w.v(en)) is not None:
        v_en = B.tavg(w.t, ven, m)
        out["ven"] = v_en
        if en != "0" and not ex.elements_on(en) and v_en > 0.5:
            out["en_pullup"] = v_en
    if il and w(f"I({il})") is not None:
        i_l = il_sign * w(f"I({il})")
        out["il_avg"] = B.tavg(w.t, i_l, m)
        out["il_max"] = float(i_l[m].max())
    # soft-start
    vref_sig = vfb if vfb is not None else (w.v(n("vout")) if n("vout") else None)
    target = out.get("vref") or out.get("vout_fixed")
    vs = w.v(ss) if ss and ss != "0" else None
    t0 = None
    if vs is not None:
        out["ss_max"] = float(vs.max())
        c = ex.gnd_of(ss, "C")
        if c:
            lo, hi = 0.15 * out["ss_max"], 0.5 * out["ss_max"]
            t1, t2 = _first_cross(w.t, vs, lo), _first_cross(w.t, vs, hi)
            if t1 is not None and t2 is not None and t2 > t1:
                out["iss"] = c * (hi - lo) / (t2 - t1)
                t0 = max(t1 - lo * (t2 - t1) / (hi - lo), 0.0)
            if vref_sig is not None and target:
                sel = (vref_sig > 0.1 * target) & (vref_sig < 0.8 * target) & (vs > 0.02)
                if sel.sum() > 20 and float(np.ptp(vs[sel])) > 0.05 * max(out["ss_max"], 0.1):
                    k, off = np.polyfit(vs[sel], vref_sig[sel], 1)
                    out["ss_k"], out["ss_off"] = float(k), float(-off)
            if t0 is None:
                t0 = _first_cross(w.t, vs, 0.02 * out["ss_max"])
    if vref_sig is not None and target:
        t10, t90 = _first_cross(w.t, vref_sig, 0.1 * target), _first_cross(w.t, vref_sig, 0.9 * target)
        if t10 is not None and t90 is not None and t90 > t10:
            out["tss"] = (t90 - t10) * 1.5
            if t0 is None:
                t0 = max(t10 - (t90 - t10) / 8, 0.0)
    if t0 is not None:
        v_in = w.v(vin) if vin else None
        vin_nom = out.get("vin", 1.0)
        v_en = w.v(en) if en and en != "0" else None
        t_uv = _first_cross(w.t, v_in, min(0.7 * vin_nom, 2.5)) if v_in is not None else 0.0
        t_en = _first_cross(w.t, v_en, min(0.5 * vin_nom, 1.0)) if v_en is not None else 0.0
        t_enable = max(t_uv or 0.0, t_en or 0.0)
        out["tdelay"] = max(t0 - t_enable, 0.0)
    if on and (von := w.v(on)) is not None:
        out["vout"] = B.tavg(w.t, von, m)
        gset = {"0", (ex.node("gnd") or "0").lower()}
        out["cout"] = sum(v for _, t in ex.elements_on(on, "C")
                          if (v := ex.value_of(t)) and ({t[1].lower(), t[2].lower()} - {on.lower()}) & gset)
    r_ls, r_hs, diode = _ron_boost(w, sw, on, il, il_sign)
    out.update(ron_ls=r_ls, ron_hs=r_hs, diode=diode)
    out["ext_diode"] = _has_ext_diode(ex, sw)
    return out


def bench_rt(ex: B.Example, base: dict):
    if "rt_r" not in base:
        return None
    e = ex.copy()
    rt = ex.node("rt")
    gset = {"0", (ex.node("gnd") or "0").lower()}
    for i, t in e.elements_on(rt, "R"):
        if ({t[1].lower(), t[2].lower()} - {rt.lower()}) & gset:
            t[3] = f"{base['rt_r'] * 1.5:.6g}"
            e.lines[i] = " ".join(t)
    return e


def bench_overload(ex: B.Example, base: dict):
    """Clamp OUT to max(Vin + 0.5, 0.75 * Vout_nom) via ideal diode + V source.

    Never short OUT to 0 on a boost converter, which would short VIN through L and D.
    """
    out = _out_node(ex)
    vin = base.get("vin")
    vout = base.get("vout")
    if out is None or vin is None or vout is None:
        return None
    vclamp = max(vin + 0.5, 0.75 * vout)
    if vclamp >= vout * 0.98:
        vclamp = max(vin + 0.2, 0.85 * vout)
    e = ex.copy()
    e.add(
        f"Vclone_ovl clone_ovl 0 {vclamp:.6g}",
        f"Dclone_ovl {out} clone_ovl clone_dideal",
        ".model clone_dideal D(Ron=10m Roff=1e8 Vfwd=0)",
    )
    return e


def bench_light(ex: B.Example, base: dict):
    """Same circuit with the output load 50x lighter (resistors x50, current sinks /50)."""
    out = _out_node(ex)
    if out is None:
        return None
    e = ex.copy()
    fb = ex.node("fb")
    changed = False
    fb_elems = {t[0].lower() for _, t in e.elements_on(fb)} if fb else set()
    gset = {"0", (ex.node("gnd") or "0").lower()}
    for i, t in e.elements_on(out):
        other = t[2] if t[1].lower() == out.lower() else t[1]
        v = e.value_of(t)
        if v is None or other.lower() not in gset:
            continue
        if t[0][:1].upper() == "R" and t[0].lower() not in fb_elems:
            t[3] = f"{v * 50:.6g}"
        elif t[0][:1].upper() == "I":
            t[3] = f"{v / 50:.6g}"
        else:
            continue
        e.lines[i] = " ".join(t)
        changed = True
    return e if changed else None


def bench_en(ex: B.Example, base: dict, tstop: float):
    en = ex.node("en")
    if not en or en == "0":
        return None
    chans, _ = boost.map_pins(ex.pins)
    en_orders = chans.get("", {}).get("en")
    if not en_orders:
        return None
    order = en_orders[0]
    e = ex.copy()
    e.replace_node_at_pin(order, "clone_en")
    top = max(3.0, float(base.get("vin") or 3.0))
    e.add(f"Vclone_en clone_en 0 PWL(0 0 {tstop / 2:.6g} {top:.6g} {tstop:.6g} 0)")
    return e


def bench_loadstep(ex: B.Example, base: dict, tstop: float):
    """Apply a +50% output load step near the end of the run to measure closed-loop bandwidth."""
    if ex.node("ith") or not base.get("cout") or not base.get("fsw"):
        return None
    out = _out_node(ex)
    vin = base.get("vin")
    vout = base.get("vout")
    il_avg = abs(base.get("il_avg") or 0.0)
    if out is None or not vin or not vout or vout <= 0:
        return None
    iout_est = il_avg * (vin / vout)
    di = 0.5 * iout_est
    if di < 1e-3:
        return None
    tstep = tstop * 0.8
    e = ex.copy()
    e.add(f"Iclone_step {out} 0 PULSE(0 {di:.6g} {tstep:.6g} 1u 1u {tstop:.6g} {2 * tstop:.6g})")
    return e


def measure_loadstep(e: B.Example, w: B.Waves, base: dict, tstop: float) -> dict:
    out = _out_node(e)
    vo = w.v(out) if out else None
    vin, vout = base.get("vin"), base.get("vout")
    if vo is None or not base.get("cout") or not base.get("fsw") or not vin or not vout:
        return {}
    tstep = tstop * 0.8
    pre = (w.t >= tstep * 0.85) & (w.t < tstep)
    post = w.t >= tstep
    if pre.sum() < 5 or post.sum() < 5:
        return {}
    v0 = B.tavg(w.t, vo, pre)
    dv = max(v0 - float(vo[post].min()), 1e-6)
    di = 0.5 * abs(base.get("il_avg") or 0.0) * (vin / vout)
    fc_est = di / (2 * math.pi * base["cout"] * dv)
    fc_nom = base["fsw"] / 12
    return {"dv": dv, "fc_est": fc_est, "fc_scale": _sat(fc_est / fc_nom, 0.25, 3.0)}


def measure_en(e: B.Example, w: B.Waves, base: dict, tstop: float, tdelay: float) -> dict:
    sw = e.node("sw")
    vin = e.node("vin")
    vs = w.v(sw)
    vi = w.v(vin) if vin else None
    if vs is None or len(w.t) < 5:
        return {}
    vin_nom = float(base.get("vin") or (np.median(vi) if vi is not None else 0.0))
    if vin_nom <= 0.1:
        return {}
    # Wait until VIN has ramped up (startup) before looking for SW pull-down pulses
    t_ready = _first_cross(w.t, vi, 0.7 * vin_nom) if vi is not None else 0.0
    t_ready = t_ready or 0.0
    m = w.t >= t_ready
    if m.sum() < 5:
        return {}
    t_m, vs_m = w.t[m], vs[m]
    # Detect low-side switch turn-on (SW pulled from >= 0.7*Vin down to <= 0.35*Vin)
    # so soft-start Vout rise does not bias the enable threshold high.
    ed = _schmitt_edges(t_m, -vs_m, -0.7 * vin_nom, -0.35 * vin_nom)
    if len(ed) < 2:
        ed = B.edges(t_m, -vs_m, -0.5 * vin_nom)
    if len(ed) < 2:
        return {}
    top = max(3.0, vin_nom)
    ramp = lambda t: top * (t / (tstop / 2) if t < tstop / 2 else max(tstop - t, 0.0) / (tstop / 2))
    # Detect active-high shutdown (switches right after Vin ready when V(en)~0, stops on rising ramp,
    # resumes on falling ramp). Only applies if EN was low in the base run.
    if base.get("ven", 0.0) < 0.2 and ed[0] < t_ready + 0.05 * tstop and ed[-1] > 0.95 * tstop:
        gaps = np.diff(ed)
        idx = int(np.argmax(gaps))
        if gaps[idx] > 0.1 * tstop:
            t_off = ed[idx]
            t_on = ed[idx + 1]
            v_off = ramp(t_off)
            v_on = ramp(max(t_on - tdelay, tstop / 2))
            return {"ven_r": max(v_off, v_on), "ven_f": min(v_off, v_on), "en_active_low": True}
    r = ramp(max(ed[0] - tdelay, 0.0))
    f = ramp(ed[-1])
    return {"ven_r": r, "ven_f": min(f, r)} if ed[-1] > tstop / 2 else {"ven_r": r}


def measure_light(e: B.Example, w: B.Waves, base: dict, fsw: float | None) -> dict:
    sw = e.node("sw")
    out = _out_node(e)
    il, _, il_sign = _inductor_info(e, sw)
    vs = w.v(sw)
    vo = w.v(out) if out else None
    if vs is None or il is None or w(f"I({il})") is None:
        return {}
    m = B.window(w, 0.3)
    if m.sum() < 5:
        return {}
    vsw_hi = max(float(np.median(vo[m])) if vo is not None else 0.0, float(np.percentile(vs[m], 98)), 1e-3)
    ed = _schmitt_edges(w.t[m], vs[m], 0.2 * vsw_hi, 0.8 * vsw_hi)
    i = il_sign * w(f"I({il})")[m]
    if len(ed) < 2:
        return {"burst": False}
    gaps = np.diff(ed)
    burst = bool(fsw and gaps.max() > 3.5 / fsw)
    res = {"burst": burst, "il_pk": float(i.max()), "pulses": int(len(ed))}
    if e.node("ith") and w.v(e.node("ith")) is not None:
        res["vith"] = B.tavg(w.t, w.v(e.node("ith")), m)
    return res


def params_from(meas: dict, pins) -> boost.Params:
    """Template parameters from the stored measurements."""
    base = meas.get("base", {})
    chans, _ = boost.map_pins(pins)
    has_vout_pin = bool(chans.get("", {}).get("vout"))
    c = boost.Channel()
    if "vref" in base:
        c.vref = base["vref"]
    elif "vout_fixed" in base:
        c.vref, c.fb_div = base["vout_fixed"], 1.0
    if base.get("fsw"):
        c.fsw = base["fsw"]
    rt2 = meas.get("rt", {})
    if base.get("rt_i") and base.get("fsw"):
        c.rt_v = base["rt_v"]
        p = 1.0
        if rt2.get("fsw") and rt2.get("rt_i") and abs(math.log(rt2["rt_i"] / base["rt_i"])) > 0.05:
            p = _sat(math.log(rt2["fsw"] / base["fsw"]) / math.log(rt2["rt_i"] / base["rt_i"]), 0.3, 2.0)
        c.rt_p = p
        c.rt_k = base["fsw"] / base["rt_i"] ** p
    if base.get("ron_ls") and base["ron_ls"] > 0:
        c.ron_ls = _sat(base["ron_ls"], 1e-3, 20)
    if base.get("ron_hs") and base["ron_hs"] > 0:
        c.ron_hs = _sat(base["ron_hs"], 1e-3, 20)
    # Synchronous rectifier only when there is no external diode on SW and a VOUT pin exists
    c.sync = (not base.get("ext_diode")) and has_vout_pin
    ovl = meas.get("overload", {})
    base_il = base.get("il_max", 0.0) or 0.0
    if ovl.get("il_max") and ovl["il_max"] >= base_il * 1.05:
        c.ilim = ovl["il_max"]
    else:
        c.ilim = max(base_il * 1.5, 0.1)
    c.iss = base.get("iss", 0.0)
    for k in ("ss_max", "ss_k", "ss_off", "tss"):
        if k in base:
            setattr(c, k, base[k])
    c.ss_k = _sat(c.ss_k, 0.2, 5)
    light = meas.get("light", {})
    if light.get("burst") and light.get("il_pk", 0.0) > 0:
        c.iburst = light["il_pk"]
        c.burst_mode = "always"
    vin_meas = base.get("vin")
    ven_meas = base.get("ven")
    en = meas.get("en", {})
    if "ven_r" in en:
        c.ven_r = en["ven_r"]
        c.ven_f = en.get("ven_f", c.ven_r * 0.9)
        if en.get("en_active_low") and (ven_meas is None or ven_meas < 0.2):
            c.en_active_low = True
    elif vin_meas:
        c.ven_r = min(0.6, 0.6 * vin_meas)
        c.ven_f = c.ven_r * 0.85
    if ven_meas is not None:
        if not c.en_active_low and ven_meas < 0.05 and base.get("fsw", 0.0) > 0:
            c.en_active_low = True
        elif not c.en_active_low and ven_meas > 0.1:
            c.ven_r = min(c.ven_r, 0.85 * ven_meas)
            c.ven_f = min(c.ven_f, 0.9 * c.ven_r)
    c.en_pullup = base.get("en_pullup", 0.0)
    # current sense: from ITH at two load points when visible, else full range over 1.5 V
    c.ics = max(c.ilim / 1.5, 0.05)
    if base.get("il_max") is not None and base.get("vith") is not None and light.get("vith") is not None and \
            abs(base["vith"] - light["vith"]) > 0.02 and "il_pk" in light and \
            (base["il_max"] - light["il_pk"]) * (base["vith"] - light["vith"]) > 0:
        c.ics = _sat((base["il_max"] - light["il_pk"]) / (base["vith"] - light["vith"]), 0.05, 100)
        c.vith0 = base["vith"] - base["il_max"] / c.ics
    c.slope = 0.3 * c.ilim
    # Add slope-compensation headroom at nominal boost duty cycle D = 1 - Vin/Vout so
    # (ipk - slope*r) still reaches the measured peak current limit at nominal D.
    if vin_meas and base.get("vout") and base["vout"] > vin_meas:
        d_nom = 1.0 - vin_meas / base["vout"]
        c.ilim = c.ilim + c.slope * d_nom
    # RHP-zero-safe internal compensation:
    #   f_rhp = Vin / (2*pi*L*I_L_avg)
    #   fc = min(fsw/12, f_rhp/3)
    #   rc scaled by Vout/Vin to account for boost D' = Vin/Vout control-to-output gain
    loop = meas.get("loop", {})
    cout, vout = base.get("cout"), base.get("vout")
    if cout and vout and c.fsw:
        fc = c.fsw / 12
        l_val = base.get("l_val")
        il_avg = abs(base.get("il_avg") or 0.0)
        if vin_meas and vin_meas > 0 and l_val and l_val > 0 and il_avg > 1e-4:
            f_rhp = vin_meas / (2 * math.pi * l_val * il_avg)
            fc = min(fc, f_rhp / 3)
        fc = max(fc * loop.get("fc_scale", 1.0), 100.0)
        boost_ratio = vout / max(vin_meas, 0.1) if vin_meas else 1.0
        c.rc = _sat(2 * math.pi * fc * cout * vout * boost_ratio / (c.vref * c.gm * c.ics), 1e3, 1e8)
        c.cc = 1 / (2 * math.pi * (fc / 4) * c.rc)
        c.cp = 1 / (2 * math.pi * (c.fsw / 3) * c.rc)
    c.tdelay = base.get("tdelay", 0.0)
    prm = boost.Params(channels={"": c})
    if vin_meas and vin_meas > 0:
        prm.vuv_r = min(0.7 * vin_meas, 2.5)
        prm.vuv_f = 0.9 * prm.vuv_r
    if "vintvcc" in base:
        prm.vintvcc = base["vintvcc"]
    return prm


def characterize(part, asc: Path, tstop=None, log=print, max_workers=4, timeout=180) -> dict:
    """Run the boost benches for `part` (inventory.Part) on example `asc`; returns measurements."""
    ex = load_example(asc, part.subckt, part.pins)
    if ex is None:
        raise ValueError(f"{part.subckt} not found in {asc.name}")
    tstop = tstop or ex.tran_stop()
    meas = {"example": str(asc), "subckt": part.subckt, "topology": "boost"}
    w = run_lt(ex, timeout=timeout)
    if not w.ok:
        raise RuntimeError(f"LTspice failed on {asc.name}: {w.log[-300:]}")
    base = measure_base(ex, w)
    meas["base"] = base
    log(f"  base: {json.dumps({k: (round(v, 6) if isinstance(v, float) else v) for k, v in base.items()})}")
    jobs = {}
    e = bench_rt(ex, base)
    if e:
        e.set_tran(f"{tstop:.6g}")
        jobs["rt"] = e
    e = bench_overload(ex, base)
    if e:
        jobs["overload"] = e
    e = bench_light(ex, base)
    if e:
        jobs["light"] = e
    e = bench_en(ex, base, tstop)
    if e:
        jobs["en"] = e
    e = bench_loadstep(ex, base, tstop)
    if e:
        jobs["loop"] = e
    if max_workers > 1 and len(jobs) > 1:
        with ThreadPoolExecutor(min(max_workers, len(jobs))) as pool:
            res = dict(zip(jobs, pool.map(lambda b: run_lt(b, timeout=timeout), jobs.values())))
    else:
        res = {k: run_lt(b, timeout=timeout) for k, b in jobs.items()}
    for k, e in jobs.items():
        w2 = res[k]
        if not w2.ok:
            log(f"  {k}: LTspice failed")
            continue
        if k == "rt":
            mb = measure_base(e, w2)
            meas[k] = {"fsw": mb["fsw"], "rt_i": mb.get("rt_v", 0) / (base["rt_r"] * 1.5)}
        elif k == "overload":
            il = base.get("il")
            sign = base.get("il_sign", 1.0)
            meas[k] = {"il_max": float((sign * w2(f"I({il})")).max())} if il and w2(f"I({il})") is not None else {}
        elif k == "light":
            meas[k] = measure_light(e, w2, base, base.get("fsw"))
        elif k == "en":
            meas[k] = measure_en(e, w2, base, tstop, base.get("tdelay", 0))
        elif k == "loop":
            meas[k] = measure_loadstep(e, w2, base, tstop)
        log(f"  {k}: {meas[k]}")
    return meas


def write_clone(part, meas, dest: Path | None = None) -> Path:
    prm = params_from(meas, part.pins)
    name = part.subckt.split()[0]
    dest = dest or config.CLONE_DIR / part.model_file
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(boost.subckt(name, part.pins, prm))
    dest.with_suffix(dest.suffix + ".json").write_text(json.dumps(
        {"measurements": meas, "params": prm.to_json()}, indent=1, default=float))
    return dest
