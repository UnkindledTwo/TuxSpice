"""Fit the step-down template (`buck.py`) to an encrypted part by running benches in LTspice.

Every bench is the part's own example circuit, run as is or with one change:
  base      as is: FB regulation point, switching frequency, RT voltage, soft-start current
            and FB/SS tracking, start-up delay, INTVCC, switch resistances, sync vs. diode
  rt        RT resistor x1.5: frequency law f = k*I(RT)^p
  overload  output shorted through 10 mOhm: peak current limit
  light     load x50 lighter: burst-mode peak current (or none)
  en        EN driven by a slow ramp up and down: EN thresholds
The measurements are stored next to the clone (<name>.json) so a template change can be
re-applied without running LTspice again.
"""
import json
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .. import config
from . import bench as B
from . import buck, roles


def _first_cross(t, v, level, start=0.0):
    m = (t >= start) & (v >= level)
    return float(t[np.argmax(m)]) if m.any() else None


def _ron(w, vin, sw, il):
    """(high-side, low-side) resistance and whether the off-time looks like a diode."""
    v_in, v_sw, i = w.v(vin), w.v(sw), w(f"I({il})") if il else None
    if v_in is None or v_sw is None or i is None:
        return None, None, False
    m = B.window(w, 0.3)
    v_in, v_sw, i = v_in[m], v_sw[m], i[m]
    big = i > 0.3 * max(i.max(), 1e-6)
    hs = big & (v_sw > 0.7 * v_in)
    ls = big & (v_sw < 0.2 * v_in)
    r_hs = float(np.median((v_in[hs] - v_sw[hs]) / i[hs])) if hs.sum() > 5 else None
    r_ls = float(np.median(-v_sw[ls] / i[ls])) if ls.sum() > 5 else None
    diode = bool(ls.sum() > 5 and np.median(v_sw[ls]) < -0.25)
    return r_hs, r_ls, diode


def measure_base(ex: B.Example, w: B.Waves, ch="") -> dict:
    n = lambda r: ex.node(r, ch)
    sw, vin, fb, ss, rt = n("sw"), n("vin"), n("fb"), n("ss"), n("rt")
    out = {}
    m = B.window(w)
    il = ex.inductor_on(sw) if sw else None
    is_umod = (sw is None) or (il is None)
    out["il"] = il
    out["is_umod"] = is_umod
    if vin and (v_in := w.v(vin)) is not None:
        out["vin"] = B.tavg(w.t, v_in, m)
    vfb = w.v(fb) if fb else None
    if vfb is not None:
        out["vref"] = B.tavg(w.t, vfb, m)
    elif n("vout") and (vv := w.v(n("vout"))) is not None:
        out["vout_fixed"] = B.tavg(w.t, vv, m)
    on = _out_node(ex, sw)
    fsw = B.switching_freq(w, sw, vin) if sw and vin else 0.0
    if fsw == 0.0:
        fsw = B.switching_freq_iv(w, ex.vin_source(ch), vout=on)
    out["fsw"] = fsw
    if rt and rt != "0" and (vrt := w.v(rt)) is not None:
        out["rt_v"] = B.tavg(w.t, vrt, m)
        r = ex.gnd_of(rt, "R")
        if r:
            out["rt_r"] = r
            out["rt_i"] = out["rt_v"] / r
    if n("intvcc") and (vicc := w.v(n("intvcc"))) is not None:
        out["vintvcc"] = B.tavg(w.t, vicc, m)
    if n("ith") and (vith := w.v(n("ith"))) is not None:
        out["vith"] = B.tavg(w.t, vith, m)
    en = n("en")
    if en and en != "0" and not ex.elements_on(en) and (ven := w.v(en)) is not None:
        v_en = B.tavg(w.t, ven, m)
        if v_en > 0.5:
            out["en_pullup"] = v_en
    gset = {"0", (ex.node("gnd") or "0").lower()}
    if on and (von := w.v(on)) is not None:
        out["vout"] = B.tavg(w.t, von, m)
        out["cout"] = sum(v for _, t in ex.elements_on(on, "C")
                          if (v := ex.value_of(t)) and ({t[1].lower(), t[2].lower()} - {on.lower()}) & gset)
    if il and w(f"I({il})") is not None:
        out["il_avg"] = B.tavg(w.t, w(f"I({il})"), m)
        out["il_max"] = float(w(f"I({il})")[m].max())
    elif on and out.get("vout") is not None:
        fb_elems = {t[0].lower() for _, t in ex.elements_on(fb)} if fb else set()
        g_load, i_load = 0.0, 0.0
        for _, t in ex.elements_on(on):
            other = t[2] if t[1].lower() == on.lower() else t[1]
            v = ex.value_of(t)
            if v is None or other.lower() not in gset:
                continue
            if t[0][:1].upper() == "R" and t[0].lower() not in fb_elems and v > 0:
                g_load += 1.0 / v
            elif t[0][:1].upper() == "I" and v > 0:
                i_load += v
        iout = out["vout"] * g_load + i_load
        if iout > 0:
            out["il_avg"] = iout
            out["il_max"] = iout * 1.15
    if fb and on and out.get("vref") and out.get("vout"):
        r_bot = ex.gnd_of(fb, "R")
        has_r_top = any(
            {t[1].lower(), t[2].lower()} == {fb.lower(), on.lower()}
            for _, t in ex.elements_on(fb, "R")
        )
        if r_bot and not has_r_top and out["vout"] > out["vref"] * 1.05:
            out["r_fb_top"] = r_bot * (out["vout"] / out["vref"] - 1.0)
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
        v_in = w.v(vin)
        en = n("en")
        v_en = w.v(en) if en and en != "0" else None
        t_uv = _first_cross(w.t, v_in, 3.0) if v_in is not None else 0.0
        t_en = _first_cross(w.t, v_en, 1.0) if v_en is not None else 0.0
        t_enable = max(t_uv or 0.0, t_en or 0.0)
        out["tdelay"] = max(t0 - t_enable, 0.0)
    r_hs, r_ls, diode = _ron(w, vin, sw, il)
    out.update(ron_hs=r_hs, ron_ls=r_ls, diode=diode)
    out["ext_diode"] = bool(sw and any(t[0][:1].upper() == "D" for _, t in ex.elements_on(sw)))
    return out


def _out_node(ex, sw):
    if sw:
        l = [t for _, t in ex.elements_on(sw, "L")]
        if l:
            t = l[0]
            return t[2] if t[1].lower() == sw.lower() else t[1]
    return ex.node("vout")


def bench_rt(ex, base):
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


def bench_overload(ex, base):
    out = _out_node(ex, ex.node("sw"))
    if out is None:
        return None
    e = ex.copy()
    e.add(f"Rclone_ovl {out} 0 10m")
    return e


def bench_light(ex, base):
    """Same circuit with the output load 50x lighter (resistors x50, current sinks /50)."""
    out = _out_node(ex, ex.node("sw"))
    if out is None:
        return None
    e = ex.copy()
    fb = ex.node("fb")
    changed = False
    fb_elems = {t[0].lower() for _, t in e.elements_on(fb)} if fb else set()
    for i, t in e.elements_on(out):
        other = t[2] if t[1].lower() == out.lower() else t[1]
        v = e.value_of(t)
        if v is None or other.lower() not in ("0", (ex.node("gnd") or "0").lower()):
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


def bench_en(ex, base, tstop):
    en = ex.node("en")
    if not en or en == "0":
        return None
    order = next(o for o, name in ex.pins if roles.role_of(name)[0] == "en")
    e = ex.copy()
    e.replace_node_at_pin(order, "clone_en")
    top = 3.0
    e.add(f"Vclone_en clone_en 0 PWL(0 0 {tstop / 2:.6g} {top} {tstop:.6g} 0)")
    return e


def bench_loadstep(ex, base, tstop):
    """Apply a +50% load step near the end of the run to measure closed-loop bandwidth."""
    if ex.node("ith") or not base.get("cout") or not base.get("fsw"):
        return None
    out = _out_node(ex, ex.node("sw"))
    di = 0.5 * abs(base.get("il_avg") or 0.0)
    if out is None or di < 1e-3:
        return None
    tstep = tstop * 0.8
    e = ex.copy()
    e.add(f"Iclone_step {out} 0 PULSE(0 {di:.6g} {tstep:.6g} 1u 1u {tstop:.6g} {2 * tstop:.6g})")
    return e


def measure_loadstep(e, w, base, tstop):
    out = _out_node(e, e.node("sw"))
    vo = w.v(out) if out else None
    if vo is None or not base.get("cout") or not base.get("fsw"):
        return {}
    tstep = tstop * 0.8
    pre = (w.t >= tstep * 0.85) & (w.t < tstep)
    post = w.t >= tstep
    if pre.sum() < 5 or post.sum() < 5:
        return {}
    v0 = B.tavg(w.t, vo, pre)
    dv = max(v0 - float(vo[post].min()), 1e-6)
    di = 0.5 * abs(base.get("il_avg") or 0.0)
    fc_est = di / (2 * math.pi * base["cout"] * dv)
    fc_nom = base["fsw"] / 12
    return {"dv": dv, "fc_est": fc_est, "fc_scale": _sat(fc_est / fc_nom, 0.25, 3.0)}


def measure_overload(e, w, base):
    il = base.get("il")
    if il and w(f"I({il})") is not None:
        return {"il_max": float(w(f"I({il})").max())}
    if w("I(Rclone_ovl)") is not None:
        return {"il_max": float(np.abs(w("I(Rclone_ovl)")).max())}
    out = _out_node(e, e.node("sw"))
    if out and w.v(out) is not None:
        return {"il_max": float(np.abs(w.v(out)).max() / 0.01)}
    return {}


def measure_en(e, w, tstop, tdelay):
    sw, vin = e.node("sw"), e.node("vin")
    vs, vi = w.v(sw), w.v(vin)
    ed = B.edges(w.t, vs, 0.5 * float(np.median(vi))) if (vs is not None and vi is not None) else []
    if len(ed) < 2:
        vsrc = e.vin_source()
        iv = -w(f"I({vsrc})") if vsrc and w(f"I({vsrc})") is not None else None
        if iv is not None and len(iv) > 5:
            i_min = float(np.percentile(iv, 5))
            i_pk = float(np.percentile(iv, 99))
            span = i_pk - i_min
            if span > 1e-3:
                ed = B.edges(w.t, iv, i_min + 0.5 * span)
    if len(ed) < 2:
        return {}
    ramp = lambda t: 3.0 * (t / (tstop / 2) if t < tstop / 2 else (tstop - t) / (tstop / 2))
    r = ramp(max(ed[0] - tdelay, 0))
    f = ramp(ed[-1])
    return {"ven_r": r, "ven_f": min(f, r)} if ed[-1] > tstop / 2 else {"ven_r": r}


def _sat(x, lo, hi):
    return min(max(x, lo), hi)


def params_from(meas: dict, pins) -> buck.Params:
    """Template parameters from the stored measurements."""
    base = meas.get("base", {})
    c = buck.Channel()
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
    if base.get("ron_hs"):
        c.ron_hs = _sat(base["ron_hs"], 1e-3, 20)
    if base.get("ron_ls"):
        c.ron_ls = _sat(base["ron_ls"], 1e-3, 20)
    c.sync = not base.get("ext_diode")
    ovl = meas.get("overload", {})
    base_il = base.get("il_max", 0.0) or 0.0
    ovl_il = (ovl.get("il_max") or 0.0) * (1.25 if base.get("is_umod") else 1.0)
    if ovl_il >= base_il * (1.35 if base.get("is_umod") else 1.05):
        c.ilim = ovl_il
    else:
        c.ilim = max(base_il * 1.5, 0.1)
    if base.get("is_umod"):
        vout_val = base.get("vout") or base.get("vout_fixed") or c.vref
        vin_val = base.get("vin") or max(vout_val * 2.0, 5.0)
        iout_val = abs(base.get("il_avg") or 0.0)
        d = _sat(vout_val / max(vin_val, vout_val + 0.1), 0.05, 0.95)
        c.l_int = _sat(vout_val * (1 - d) / (0.3 * max(iout_val, 0.05) * max(c.fsw, 1e3)), 0.1e-6, 100e-6)
        ron_def = min(0.05, 0.2 / max(c.ilim, 1.0))
        if not base.get("ron_hs"):
            c.ron_hs = ron_def
        if not base.get("ron_ls"):
            c.ron_ls = ron_def
    if base.get("r_fb_top"):
        c.r_fb_top = base["r_fb_top"]
    c.iss = base.get("iss", 0.0)
    for k in ("ss_max", "ss_k", "ss_off", "tss"):
        if k in base:
            setattr(c, k, base[k])
    c.ss_k = _sat(c.ss_k, 0.2, 5)
    light = meas.get("light", {})
    if light.get("burst") and light.get("il_pk"):
        c.iburst = light["il_pk"]
        c.burst_mode = "always"
    en = meas.get("en", {})
    if "ven_r" in en:
        c.ven_r = en["ven_r"]
        c.ven_f = en.get("ven_f", c.ven_r * 0.9)
    c.en_pullup = base.get("en_pullup", 0.0)
    # current sense: from ITH at two load points when the pin is visible, else a gain that
    # puts the full current range on 1.5 V of internal ITH
    c.ics = max(c.ilim / 1.5, 0.05)
    if base.get("il_max") is not None and base.get("vith") is not None and light.get("vith") is not None and \
            abs(base["vith"] - light["vith"]) > 0.02 and "il_pk" in light and \
            (base["il_max"] - light["il_pk"]) * (base["vith"] - light["vith"]) > 0:
        c.ics = _sat((base["il_max"] - light["il_pk"]) / (base["vith"] - light["vith"]), 0.05, 100)
        c.vith0 = base["vith"] - base["il_max"] / c.ics
    c.slope = 0.3 * c.ilim
    # internal compensation, sized for the example's output capacitor (the vendor's design
    # point): crossover fc = fsw/12, zero at fc/4, ripple-filter pole at fsw/3
    loop = meas.get("loop", {})
    cout, vout = base.get("cout"), base.get("vout")
    if cout and vout and c.fsw:
        fc = c.fsw / 12 * loop.get("fc_scale", 1.0)
        c.rc = _sat(2 * math.pi * fc * cout * vout / (c.vref * c.gm * c.ics), 1e3, 1e8)
        c.cc = 1 / (2 * math.pi * (fc / 4) * c.rc)
        c.cp = 1 / (2 * math.pi * (c.fsw / 3) * c.rc)
    c.tdelay = base.get("tdelay", 0.0)
    prm = buck.Params(channels={"": c})
    if "vintvcc" in base:
        prm.vintvcc = base["vintvcc"]
    return prm


def measure_light(e, w, fsw):
    sw, vin = e.node("sw"), e.node("vin")
    il = e.inductor_on(sw) if sw else None
    vs, vi = w.v(sw), w.v(vin)
    m = B.window(w, 0.3)
    vsrc = e.vin_source()
    iv = -w(f"I({vsrc})")[m] if vsrc and w(f"I({vsrc})") is not None else None
    if vs is not None and vi is not None:
        ed = B.edges(w.t[m], vs[m], 0.5 * float(np.median(vi[m])))
    elif iv is not None and len(iv) > 5:
        i_min = float(np.percentile(iv, 5))
        i_pk = float(np.percentile(iv, 99))
        span = i_pk - i_min
        ed = B.edges(w.t[m], iv, i_min + 0.5 * span) if span > 1e-4 else []
    else:
        return {}
    if len(ed) < 2:
        return {"burst": False}
    gaps = np.diff(ed)
    burst = bool(fsw and gaps.max() > 3.5 / fsw)
    out = {"burst": burst, "pulses": len(ed)}
    if il and w(f"I({il})") is not None:
        out["il_pk"] = float(w(f"I({il})")[m].max())
    elif iv is not None:
        out["il_pk"] = float(iv.max())
    if e.node("ith") and w.v(e.node("ith")) is not None:
        out["vith"] = B.tavg(w.t, w.v(e.node("ith")), m)
    return out


def characterize(part, asc: Path, tstop=None, log=print, max_workers=4, timeout=180) -> dict:
    """Run the benches for `part` (inventory.Part) on example `asc`; returns measurements."""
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
    short = min(tstop, max(200 / max(base.get("fsw") or 1e5, 1), tstop * 0.3))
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
            res = dict(zip(jobs, pool.map(lambda b: B.run_lt(b, timeout=timeout), jobs.values())))
    else:
        res = {k: B.run_lt(b, timeout=timeout) for k, b in jobs.items()}
    for k, e in jobs.items():
        w2 = res[k]
        if not w2.ok:
            log(f"  {k}: LTspice failed")
            continue
        if k == "rt":
            mb = measure_base(e, w2)
            meas[k] = {"fsw": mb["fsw"], "rt_i": mb.get("rt_v", 0) / (base["rt_r"] * 1.5)}
        elif k == "overload":
            meas[k] = measure_overload(e, w2, base)
        elif k == "light":
            meas[k] = measure_light(e, w2, base.get("fsw"))
        elif k == "en":
            meas[k] = measure_en(e, w2, tstop, base.get("tdelay", 0))
        elif k == "loop":
            meas[k] = measure_loadstep(e, w2, base, tstop)
        log(f"  {k}: {meas[k]}")
    return meas


def write_clone(part, meas, dest: Path | None = None) -> Path:
    prm = params_from(meas, part.pins)
    name = part.subckt.split()[0]
    dest = dest or config.CLONE_DIR / part.model_file
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(buck.subckt(name, part.pins, prm))
    dest.with_suffix(dest.suffix + ".json").write_text(json.dumps(
        {"measurements": meas, "params": prm.to_json()}, indent=1, default=float))
    return dest
