"""Fit the op-amp template (`opamp.py`) to an encrypted part using LTspice benches.

Dedicated black-box benches (run in LTspice under Wine via `ltspice.py`):
  en     (only if EN/SHDN pin exists) DC sweep of enable pin: polarity, threshold, iq_shdn
  op     unity-gain follower `.op`: vos, ib, iq
  ac     big-L / big-C open-loop `.ac`: aol, gbw
  isc    shorted-output `.dc`: isc (source & sink current limit)
  step   non-inverting gain-of-2 `.tran` overdrive step: sr, voh_drop, vol_drop

Measurements are saved next to the clone (`<file>.json` in `config.CLONE_DIR`) so template
updates can be re-rendered without re-running LTspice.
"""
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .. import config
from ..sim import spicenum
from . import bench as B
from . import ltspice, opamp
from .opamp import (
    OpAmpParams,
    OpAmpPinMap,
    classify_opamp_pins,
    default_en_active_high,
    is_supported_opamp,
)

__all__ = [
    "OpAmpParams",
    "OpAmpPinMap",
    "classify_opamp_pins",
    "is_supported_opamp",
    "extract_supplies",
    "characterize_opamp",
    "params_from",
    "write_opamp_clone",
    "fit_opamp",
    "compare_opamp",
]


def _sat(x: float, lo: float, hi: float) -> float:
    return min(max(x, lo), hi)


def _g(x: float) -> str:
    return f"{x:.6g}"


def _dc_source_voltage(ex: B.Example, node: str) -> float | None:
    """Return DC voltage of a ground-referenced V source connected to `node`, if any."""
    if not node or node == "0":
        return 0.0
    for _, tok in ex.elements_on(node, "V"):
        if len(tok) < 4:
            continue
        n1, n2 = tok[1].lower(), tok[2].lower()
        if n1 == node.lower() and n2 == "0":
            sign = 1.0
        elif n2 == node.lower() and n1 == "0":
            sign = -1.0
        else:
            continue
        rest = " ".join(tok[3:]).upper()
        if any(k in rest for k in ("PWL", "PULSE", "SIN", "EXP", "SFFM")):
            continue
        val_tok = tok[4] if tok[3].upper() == "DC" and len(tok) > 4 else tok[3]
        v = spicenum.parse(val_tok)
        if v is not None:
            return sign * v
    return None


def _pick_example(part, asc: Path | None = None) -> Path | None:
    if asc is not None:
        return Path(asc)
    if not part.examples:
        return None
    # Prefer an example whose stem matches the part's subckt / model_file
    stem = Path(part.model_file).stem.lower()
    for rel in part.examples:
        p = config.EXAMPLES_DIR / rel
        if p.stem.lower() == stem and p.exists():
            return p
    for rel in part.examples:
        p = config.EXAMPLES_DIR / rel
        if p.exists():
            return p
    return None


def extract_supplies(part, asc: Path | None = None) -> tuple[float, float]:
    """Infer (vpos, vneg) supply rails from the part's example `.asc`, defaulting to (+5, -5)."""
    pm = classify_opamp_pins(part.pins)
    p = _pick_example(part, asc)
    if p is not None and pm.vp and pm.vn:
        ex = B.load_example(p, part.subckt, part.pins)
        if ex is not None:
            vp_n = ex.nodes[pm.vp[0] - 1]
            vn_n = ex.nodes[pm.vn[0] - 1]
            vp_v = _dc_source_voltage(ex, vp_n)
            vn_v = _dc_source_voltage(ex, vn_n)
            if vp_v is not None and vn_v is not None and vp_v - vn_v >= 1.5:
                return float(vp_v), float(vn_v)
            if vp_v is not None and vp_v >= 1.8:
                return float(vp_v), 0.0
    return 5.0, -5.0


def _dut_instance(part, pm: OpAmpPinMap, ch0: str, ch0_nodes: dict[str, str],
                  en_node: str | None = None) -> tuple[str, list[str]]:
    """Build `Xdut ... <subckt>` and any tie lines for unused channels."""
    nports = max(o for o, _ in part.pins)
    nodes = [f"nc_{o}" for o in range(1, nports + 1)]
    extra_lines = []

    for o in pm.vp:
        nodes[o - 1] = "vp"
    for o in pm.vn:
        nodes[o - 1] = "vn"
    for o in pm.gnd:
        if o not in pm.vn:
            nodes[o - 1] = "gnd_ref"
    for o in pm.sdcom:
        nodes[o - 1] = "sdcom"
    if en_node is not None:
        for o in pm.en:
            nodes[o - 1] = en_node

    for ch, cmap in pm.channels.items():
        if ch == ch0:
            nodes[cmap["inp"] - 1] = ch0_nodes["inp"]
            nodes[cmap["inn"] - 1] = ch0_nodes["inn"]
            nodes[cmap["out"] - 1] = ch0_nodes["out"]
            if "en" in cmap and en_node is not None:
                nodes[cmap["en"] - 1] = en_node
        elif all(k in cmap for k in ("inp", "inn", "out")):
            # Wire unused channels as quiet unity-gain followers at mid-rail
            out_u = f"out_unused_{ch.lower()}"
            nodes[cmap["inp"] - 1] = "vmid"
            nodes[cmap["inn"] - 1] = out_u
            nodes[cmap["out"] - 1] = out_u
            if "en" in cmap and en_node is not None:
                nodes[cmap["en"] - 1] = en_node

    subckt_name = part.subckt.split()[0]
    xline = f"Xdut {' '.join(nodes)} {subckt_name}"
    return xline, extra_lines


def _bench_header(part, pm: OpAmpPinMap, vpos: float, vneg: float,
                  en_bias: float | None = None) -> tuple[list[str], str | None]:
    """Common supply/reference sources for black-box op-amp benches."""
    vmid = 0.5 * (vpos + vneg)
    lines = [
        f"* TuxSpice op-amp bench for {part.subckt}",
        f".lib {part.model_file}",
        f"Vvp vp 0 {_g(vpos)}",
        f"Vvn vn 0 {_g(vneg)}",
        f"Vmid vmid 0 {_g(vmid)}",
    ]
    has_sep_gnd = bool(pm.gnd) and any(o not in pm.vn for o in pm.gnd)
    if has_sep_gnd:
        lines.append(f"Vgnd gnd_ref 0 {_g(vmid if vneg < 0 else 0.0)}")
    if pm.sdcom:
        sdcom_v = 0.0 if (vneg <= 0.0 <= vpos) else vneg
        lines.append(f"Vsdcom sdcom 0 {_g(sdcom_v)}")

    en_node = None
    if pm.has_en and en_bias is not None:
        ref = "sdcom" if pm.sdcom else ("gnd_ref" if has_sep_gnd else "vn")
        lines.append(f"Ven en_pin {ref} {_g(en_bias)}")
        en_node = "en_pin"
    return lines, en_node


def _en_ref_voltage(pm: OpAmpPinMap, vpos: float, vneg: float) -> float:
    if pm.sdcom:
        return 0.0 if (vneg <= 0.0 <= vpos) else vneg
    if pm.gnd and any(o not in pm.vn for o in pm.gnd):
        return 0.5 * (vpos + vneg) if vneg < 0 else 0.0
    return vneg


def _en_pin_name(part, pm: OpAmpPinMap) -> str:
    by_ord = {o: n for o, n in part.pins}
    if pm.en:
        return by_ord.get(pm.en[0], "EN")
    for ch in pm.complete_channels():
        if "en" in pm.channels[ch]:
            return by_ord.get(pm.channels[ch]["en"], "EN")
    return "EN"


# ------------------------------------------------------------------ benches

def bench_en(part, pm: OpAmpPinMap, vpos: float, vneg: float) -> tuple[str, float, float]:
    """DC sweep of the enable/shutdown pin to find polarity, threshold, and iq_shdn."""
    ch0 = pm.complete_channels()[0]
    vmid = 0.5 * (vpos + vneg)
    vsup = vpos - vneg
    vref = _en_ref_voltage(pm, vpos, vneg)
    v_span = min(max(vpos - vref, 2.0), 5.0)
    v_step = v_span / 100.0
    v_tgt = vmid + 0.25 * vsup

    lines, _ = _bench_header(part, pm, vpos, vneg, en_bias=None)
    has_sep_gnd = bool(pm.gnd) and any(o not in pm.vn for o in pm.gnd)
    ref = "sdcom" if pm.sdcom else ("gnd_ref" if has_sep_gnd else "vn")
    lines.append(f"Ven en_pin {ref} 0")
    lines.append(f"Vinp inp 0 {_g(v_tgt)}")
    lines.append("Rpull out vmid 10k")
    xline, extra = _dut_instance(part, pm, ch0, {"inp": "inp", "inn": "out", "out": "out"}, en_node="en_pin")
    lines += extra + [xline]
    lines.append(f".dc Ven 0 {_g(v_span)} {_g(v_step)}")
    lines.append(".save V(out) I(Vvp) I(Vvn)")
    lines.append(".end")
    return "\n".join(lines) + "\n", v_span, v_tgt


def measure_en(res: ltspice.Result, pm: OpAmpPinMap, vpos: float, vneg: float,
               v_span: float, v_tgt: float) -> dict:
    p = res.plot("dc")
    if p is None or len(p.x) < 5:
        return {}
    ven = np.real(p.x)
    vout = p.get("V(out)")
    if vout is None:
        return {}
    vout = np.real(vout)
    ivp = p.get("I(Vvp)")
    iq_arr = (-np.real(ivp)) / max(len(pm.complete_channels()), 1) if ivp is not None else None

    vmid = 0.5 * (vpos + vneg)
    err_lo = abs(float(vout[0]) - v_tgt)
    err_hi = abs(float(vout[-1]) - v_tgt)
    span_out = abs(float(vout[-1]) - float(vout[0]))
    if span_out < 0.05 * abs(v_tgt - vmid):
        return {}

    active_high = err_hi < err_lo
    mid_v = 0.5 * (float(vout[0]) + float(vout[-1]))
    # Find crossing of mid_v
    diff = vout - mid_v
    idx = np.nonzero(diff[:-1] * diff[1:] <= 0)[0]
    if len(idx):
        k = int(idx[0])
        denom = float(vout[k + 1] - vout[k])
        frac = (mid_v - float(vout[k])) / denom if abs(denom) > 1e-12 else 0.5
        en_thresh = float(ven[k] + frac * (ven[k + 1] - ven[k]))
    else:
        en_thresh = 0.5 * v_span

    out = {
        "en_active_high": active_high,
        "en_thresh": _sat(en_thresh, 0.05, v_span - 0.05),
        "en_bias": v_span if active_high else 0.0,
    }
    if iq_arr is not None:
        iq_off = float(iq_arr[0] if active_high else iq_arr[-1])
        out["iq_shdn"] = max(iq_off, 0.0)
    return out


def bench_op(part, pm: OpAmpPinMap, vpos: float, vneg: float, en_bias: float | None = None) -> str:
    """Unity-gain follower `.op` bench for vos, ib, and iq."""
    ch0 = pm.complete_channels()[0]
    lines, en_node = _bench_header(part, pm, vpos, vneg, en_bias=en_bias)
    lines.append("Vib vmid inp 0")
    xline, extra = _dut_instance(part, pm, ch0, {"inp": "inp", "inn": "out", "out": "out"}, en_node=en_node)
    lines += extra + [xline]
    lines.append(".op")
    lines.append(".end")
    return "\n".join(lines) + "\n"


def measure_op(res: ltspice.Result, pm: OpAmpPinMap, vpos: float, vneg: float) -> dict:
    p = res.plot("op")
    if p is None:
        return {}
    vmid = 0.5 * (vpos + vneg)
    out = {}
    vout = p.get("V(out)")
    vinp = p.get("V(inp)")
    if vout is not None and vinp is not None:
        out["vos"] = float(np.real(vout[0]) - np.real(vinp[0]))
    elif vout is not None:
        out["vos"] = float(np.real(vout[0]) - vmid)
    ib = p.get("I(Vib)")
    if ib is not None:
        out["ib"] = float(np.real(ib[0]))
    ivp = p.get("I(Vvp)")
    ivn = p.get("I(Vvn)")
    nch = max(len(pm.complete_channels()), 1)
    if ivp is not None and ivn is not None:
        iq_p = -float(np.real(ivp[0])) / nch
        iq_n = float(np.real(ivn[0])) / nch
        out["iq"] = max(0.5 * (iq_p + iq_n), 0.0)
    elif ivp is not None:
        out["iq"] = max(-float(np.real(ivp[0])) / nch, 0.0)
    return out


def bench_ac(part, pm: OpAmpPinMap, vpos: float, vneg: float, en_bias: float | None = None) -> str:
    """Big-L / Big-C open-loop `.ac` bench for Aol and GBW."""
    ch0 = pm.complete_channels()[0]
    vmid = 0.5 * (vpos + vneg)
    lines, en_node = _bench_header(part, pm, vpos, vneg, en_bias=en_bias)
    lines += [
        "Lfb out inn 1G",
        f"Vac ac_in 0 DC {_g(vmid)} AC 1",
        "Cac ac_in inn 1G",
        "Rload out vmid 100k",
    ]
    xline, extra = _dut_instance(part, pm, ch0, {"inp": "vmid", "inn": "inn", "out": "out"}, en_node=en_node)
    lines += extra + [xline]
    lines.append(".ac dec 20 0.01 1G")
    lines.append(".save V(out)")
    lines.append(".end")
    return "\n".join(lines) + "\n"


def measure_ac(res: ltspice.Result) -> dict:
    p = res.plot("ac")
    if p is None or len(p.x) < 10:
        return {}
    freq = np.real(p.x)
    vout = p.get("V(out)")
    if vout is None:
        return {}
    mag = np.abs(vout)
    out = {}
    aol = float(np.max(mag[:5]))
    if aol > 1.0:
        out["aol"] = aol

    # Find unity-gain (0 dB) downward crossing in log-log space
    gbw = None
    for k in range(len(mag) - 1):
        if mag[k] >= 1.0 and mag[k + 1] < 1.0 and freq[k] > 0:
            lf0, lf1 = math.log10(freq[k]), math.log10(freq[k + 1])
            lm0, lm1 = math.log10(max(mag[k], 1e-12)), math.log10(max(mag[k + 1], 1e-12))
            if lm0 != lm1:
                gbw = 10.0 ** (lf0 + (0.0 - lm0) * (lf1 - lf0) / (lm1 - lm0))
            else:
                gbw = float(freq[k])
            break
    # Fallback: extrapolate from 20 dB (mag = 10) crossing if unity-gain wasn't reached
    if gbw is None:
        for k in range(len(mag) - 1):
            if mag[k] >= 10.0 and mag[k + 1] < 10.0 and freq[k] > 0:
                lf0, lf1 = math.log10(freq[k]), math.log10(freq[k + 1])
                lm0, lm1 = math.log10(max(mag[k], 1e-12)), math.log10(max(mag[k + 1], 1e-12))
                f10 = 10.0 ** (lf0 + (1.0 - lm0) * (lf1 - lf0) / (lm1 - lm0)) if lm0 != lm1 else float(freq[k])
                gbw = 10.0 * f10
                break
    if gbw is not None and gbw > 10.0:
        out["gbw"] = gbw
    return out


def bench_isc(part, pm: OpAmpPinMap, vpos: float, vneg: float, en_bias: float | None = None) -> str:
    """Shorted-output `.dc` bench for source/sink short-circuit current limit."""
    ch0 = pm.complete_channels()[0]
    lines, en_node = _bench_header(part, pm, vpos, vneg, en_bias=en_bias)
    lines += [
        "Vdiff inp vmid 0",
        "Visc out vmid 0",
    ]
    xline, extra = _dut_instance(part, pm, ch0, {"inp": "inp", "inn": "vmid", "out": "out"}, en_node=en_node)
    lines += extra + [xline]
    lines.append(".dc Vdiff -0.5 0.5 0.5")
    lines.append(".save I(Visc)")
    lines.append(".end")
    return "\n".join(lines) + "\n"


def measure_isc(res: ltspice.Result) -> dict:
    p = res.plot("dc")
    if p is None:
        return {}
    iv = p.get("I(Visc)")
    if iv is None or len(iv) < 2:
        return {}
    iv = np.real(iv)
    isc_snk = abs(float(iv[0]))
    isc_src = abs(float(iv[-1]))
    isc = 0.5 * (isc_src + isc_snk)
    if isc > 1e-5:
        return {"isc_src": isc_src, "isc_snk": isc_snk, "isc": isc}
    return {}


def bench_step(part, pm: OpAmpPinMap, vpos: float, vneg: float, gbw: float,
               en_bias: float | None = None) -> tuple[str, float, float]:
    """Inverting gain-of-5 overdrive step bench for slew rate and rail swing headroom.

    Starts at mid-rail (zero differential overdrive at DC) then drives Vol -> Voh -> Vol
    so input common-mode stays fixed at mid-rail and input clamp diodes never latch at t=0.
    """
    ch0 = pm.complete_channels()[0]
    vmid = 0.5 * (vpos + vneg)
    vsup = vpos - vneg
    # Gain = -5 around vmid: ±0.12*vsup at input commands ∓0.60*vsup (0.1*vsup past each rail)
    v_in_lo_out = vmid + 0.12 * vsup   # drives output to Vol
    v_in_hi_out = vmid - 0.12 * vsup   # drives output to Voh

    # Scale pulse width to the part's GBW so both slow (10 kHz) and fast (500 MHz) parts settle
    t_slew_est = vsup / max(0.05 * gbw, 1e4)
    pw = _sat(15.0 * t_slew_est, 2e-6, 5e-3)
    tr = pw / 1000.0
    t_pre = 0.1 * pw
    t0 = t_pre + 0.8 * pw              # rising edge (Vol -> Voh) starts at t0
    t1 = t0 + pw                       # falling edge (Voh -> Vol) starts at t1
    tstop = t1 + pw
    tmax = pw / 200.0

    pwl = (
        f"PWL(0 {_g(vmid)} {_g(t_pre)} {_g(vmid)} {_g(t_pre + tr)} {_g(v_in_lo_out)} "
        f"{_g(t0)} {_g(v_in_lo_out)} {_g(t0 + tr)} {_g(v_in_hi_out)} "
        f"{_g(t1)} {_g(v_in_hi_out)} {_g(t1 + tr)} {_g(v_in_lo_out)} {_g(tstop)} {_g(v_in_lo_out)})"
    )

    lines, en_node = _bench_header(part, pm, vpos, vneg, en_bias=en_bias)
    lines += [
        f"Vin in_src 0 {pwl}",
        "R1 in_src inn 20k",
        "R2 out inn 100k",
        "Rload out vmid 100k",
    ]
    xline, extra = _dut_instance(part, pm, ch0, {"inp": "vmid", "inn": "inn", "out": "out"}, en_node=en_node)
    lines += extra + [xline]
    lines.append(f".tran 0 {_g(tstop)} 0 {_g(tmax)}")
    lines.append(".save V(out)")
    lines.append(".end")
    return "\n".join(lines) + "\n", t0, pw


def _crossing_time(t: np.ndarray, v: np.ndarray, level: float, rising: bool) -> float | None:
    a = v - level
    if rising:
        idx = np.nonzero((a[:-1] < 0) & (a[1:] >= 0))[0]
    else:
        idx = np.nonzero((a[:-1] > 0) & (a[1:] <= 0))[0]
    if not len(idx):
        return None
    k = int(idx[0])
    dv = float(a[k + 1] - a[k])
    return float(t[k] - a[k] * (t[k + 1] - t[k]) / dv) if abs(dv) > 1e-15 else float(t[k])


def measure_step(res: ltspice.Result, vpos: float, vneg: float, t0: float, pw: float) -> dict:
    p = res.plot("tran")
    if p is None or len(p.x) < 20:
        return {}
    t = np.real(p.x)
    vout = p.get("V(out)")
    if vout is None:
        return {}
    vout = np.real(vout)

    # Steady-state high and low rail plateaus
    m_hi = (t >= t0 + 0.6 * pw) & (t <= t0 + 0.95 * pw)
    m_lo = (t >= t0 + 1.6 * pw) & (t <= t[-1])
    voh = float(np.median(vout[m_hi])) if m_hi.sum() >= 3 else float(np.percentile(vout, 98))
    vol = float(np.median(vout[m_lo])) if m_lo.sum() >= 3 else float(np.percentile(vout, 2))

    swing = voh - vol
    if swing < 0.2 * (vpos - vneg):
        return {}

    out = {
        "voh": voh,
        "vol": vol,
        "voh_drop": max(vpos - voh, 1e-3),
        "vol_drop": max(vol - vneg, 1e-3),
    }

    v20 = vol + 0.2 * swing
    v80 = vol + 0.8 * swing

    # Rising edge in [t0, t0 + pw]
    mr = (t >= t0) & (t <= t0 + pw)
    sr_vals = []
    if mr.sum() >= 5:
        t20 = _crossing_time(t[mr], vout[mr], v20, rising=True)
        t80 = _crossing_time(t[mr], vout[mr], v80, rising=True)
        if t20 is not None and t80 is not None and t80 > t20:
            sr_r = (v80 - v20) / (t80 - t20)
            out["sr_rise"] = sr_r
            sr_vals.append(sr_r)

    # Falling edge in [t0 + pw, t[-1]]
    mf = t >= t0 + pw
    if mf.sum() >= 5:
        t80f = _crossing_time(t[mf], vout[mf], v80, rising=False)
        t20f = _crossing_time(t[mf], vout[mf], v20, rising=False)
        if t80f is not None and t20f is not None and t20f > t80f:
            sr_f = (v80 - v20) / (t20f - t80f)
            out["sr_fall"] = sr_f
            sr_vals.append(sr_f)

    if sr_vals:
        out["sr"] = float(sum(sr_vals) / len(sr_vals))
    return out


# ------------------------------------------------------------------ fitting & I/O

def params_from(meas: dict, pins) -> OpAmpParams:
    """Build `OpAmpParams` from stored bench measurements."""
    p = OpAmpParams()
    op_m = meas.get("op", {})
    ac_m = meas.get("ac", {})
    st_m = meas.get("step", {})
    isc_m = meas.get("isc", {})
    en_m = meas.get("en", {})

    if "vos" in op_m:
        p.vos = _sat(float(op_m["vos"]), -0.5, 0.5)
    if "ib" in op_m:
        p.ib = _sat(float(op_m["ib"]), -1e-3, 1e-3)
    if "iq" in op_m:
        p.iq = _sat(float(op_m["iq"]), 1e-8, 0.5)

    if "aol" in ac_m:
        p.aol = _sat(float(ac_m["aol"]), 100.0, 1e9)
    if "gbw" in ac_m:
        p.gbw = _sat(float(ac_m["gbw"]), 100.0, 5e9)

    if "sr" in st_m:
        p.sr = _sat(float(st_m["sr"]), 1e2, 5e10)
    else:
        # Reasonable fallback proportional to GBW (~1 V/us per MHz)
        p.sr = _sat(p.gbw, 1e3, 1e9)

    if "voh_drop" in st_m:
        p.voh_drop = _sat(float(st_m["voh_drop"]), 1e-3, 5.0)
    if "vol_drop" in st_m:
        p.vol_drop = _sat(float(st_m["vol_drop"]), 1e-3, 5.0)

    if "isc" in isc_m:
        p.isc = _sat(float(isc_m["isc"]), 1e-4, 2.0)

    if "en_active_high" in en_m:
        p.en_active_high = bool(en_m["en_active_high"])
    else:
        pm = classify_opamp_pins(pins)
        if pm.has_en:
            by_ord = {o: n for o, n in pins}
            o_en = pm.en[0] if pm.en else next(
                pm.channels[c]["en"] for c in pm.complete_channels() if "en" in pm.channels[c]
            )
            p.en_active_high = default_en_active_high(by_ord.get(o_en, "EN"))
    if "en_thresh" in en_m:
        p.en_thresh = float(en_m["en_thresh"])
    if "iq_shdn" in en_m:
        p.iq_shdn = _sat(float(en_m["iq_shdn"]), 0.0, p.iq)

    return p


def characterize_opamp(part, asc: Path | None = None, log=print,
                       max_workers: int = 4, timeout: float = 30.0) -> dict:
    """Run all black-box op-amp benches in LTspice and return the measurements dict."""
    pm = classify_opamp_pins(part.pins)
    if not is_supported_opamp(part.pins):
        raise ValueError(f"{part.subckt}: unsupported op-amp pinout {part.pins}")

    vpos, vneg = extract_supplies(part, asc)
    meas = {
        "subckt": part.subckt,
        "model_file": part.model_file,
        "vpos": vpos,
        "vneg": vneg,
    }
    ex_path = _pick_example(part, asc)
    if ex_path is not None:
        meas["example"] = str(ex_path)

    # 1. Optional enable/shutdown sweep first so we know the exact enabled bias voltage
    en_bias = None
    if pm.has_en:
        net_en, v_span, v_tgt = bench_en(part, pm, vpos, vneg)
        r_en = ltspice.run(B.ltspice_ascii(net_en), name=f"{part.subckt}_en", timeout=timeout)
        if r_en.ok:
            en_m = measure_en(r_en, pm, vpos, vneg, v_span, v_tgt)
            if en_m:
                meas["en"] = en_m
                en_bias = en_m["en_bias"]
                log(f"  en: {en_m}")
        if en_bias is None:
            # Fallback to pin-name polarity heuristic
            act_hi = default_en_active_high(_en_pin_name(part, pm))
            en_bias = v_span if act_hi else 0.0

    # 2. Run op, ac, isc in parallel
    jobs = {
        "op": bench_op(part, pm, vpos, vneg, en_bias=en_bias),
        "ac": bench_ac(part, pm, vpos, vneg, en_bias=en_bias),
        "isc": bench_isc(part, pm, vpos, vneg, en_bias=en_bias),
    }
    if max_workers > 1:
        with ThreadPoolExecutor(min(max_workers, len(jobs))) as pool:
            res = dict(zip(jobs, pool.map(
                lambda kv: ltspice.run(B.ltspice_ascii(kv[1]), name=f"{part.subckt}_{kv[0]}", timeout=timeout),
                jobs.items(),
            )))
    else:
        res = {k: ltspice.run(B.ltspice_ascii(v), name=f"{part.subckt}_{k}", timeout=timeout)
               for k, v in jobs.items()}

    if res["op"].ok:
        meas["op"] = measure_op(res["op"], pm, vpos, vneg)
        log(f"  op: {meas['op']}")
    else:
        log(f"  op: LTspice failed ({res['op'].log[-120:].strip()})")

    if res["ac"].ok:
        meas["ac"] = measure_ac(res["ac"])
        log(f"  ac: {meas['ac']}")
    else:
        log(f"  ac: LTspice failed ({res['ac'].log[-120:].strip()})")

    if res["isc"].ok:
        meas["isc"] = measure_isc(res["isc"])
        log(f"  isc: {meas['isc']}")
    else:
        log(f"  isc: LTspice failed ({res['isc'].log[-120:].strip()})")

    # 3. Large-signal step / rail-swing bench scaled to measured GBW
    gbw_est = float(meas.get("ac", {}).get("gbw", 1e6))
    net_st, t0, pw = bench_step(part, pm, vpos, vneg, gbw_est, en_bias=en_bias)
    r_st = ltspice.run(B.ltspice_ascii(net_st), name=f"{part.subckt}_step", timeout=timeout)
    if r_st.ok:
        meas["step"] = measure_step(r_st, vpos, vneg, t0, pw)
        log(f"  step: {meas['step']}")
    else:
        log(f"  step: LTspice failed ({r_st.log[-120:].strip()})")

    return meas


def write_opamp_clone(part, meas: dict, dest: Path | None = None) -> Path:
    """Render and write `<file>` and `<file>.json` into `config.CLONE_DIR` (or `dest`)."""
    prm = params_from(meas, part.pins)
    name = part.subckt.split()[0]
    dest = Path(dest) if dest is not None else config.CLONE_DIR / part.model_file
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(opamp.render_opamp(name, part.pins, prm))
    dest.with_suffix(dest.suffix + ".json").write_text(json.dumps(
        {"measurements": meas, "params": prm.to_json()}, indent=1, default=float
    ))
    return dest


def fit_opamp(part, asc: Path | None = None, dest: Path | None = None,
              log=print, max_workers: int = 4, timeout: float = 30.0) -> tuple[dict, OpAmpParams, Path]:
    """Characterize `part` in LTspice, fit `OpAmpParams`, and write the clone."""
    meas = characterize_opamp(part, asc=asc, log=log, max_workers=max_workers, timeout=timeout)
    prm = params_from(meas, part.pins)
    path = write_opamp_clone(part, meas, dest=dest)
    return meas, prm, path


def compare_opamp(part, asc: Path | None = None, timeout: float = 30.0) -> dict:
    """Run `part`'s example `.asc` in LTspice (encrypted) and TuxSpice (clone) and compare output."""
    ex_path = _pick_example(part, asc)
    if ex_path is None:
        raise ValueError(f"{part.subckt}: no example .asc found")
    ex = B.load_example(ex_path, part.subckt, part.pins)
    if ex is None:
        raise ValueError(f"{part.subckt} not found in {ex_path.name}")

    pm = classify_opamp_pins(part.pins)
    ch0 = pm.complete_channels()[0]
    out_node = ex.nodes[pm.channels[ch0]["out"] - 1]

    w_lt = B.run_lt(ex, timeout=timeout)
    w_tux = B.run_tux(ex, timeout=timeout)

    rep = {
        "example": ex_path.name,
        "out_node": out_node,
        "lt_ok": w_lt.ok,
        "tux_ok": w_tux.ok,
        "lt_seconds": round(w_lt.seconds, 3),
        "tux_seconds": round(w_tux.seconds, 3),
    }
    if not (w_lt.ok and w_tux.ok):
        rep["ok"] = False
        rep["lt_err"] = "" if w_lt.ok else w_lt.log[-200:]
        rep["tux_err"] = "" if w_tux.ok else w_tux.log[-200:]
        return rep

    v_lt = w_lt.v(out_node)
    v_tux = w_tux.v(out_node)
    if v_lt is None or v_tux is None or len(w_lt.t) < 2 or len(w_tux.t) < 2:
        rep["ok"] = False
        return rep

    t_start = max(float(w_lt.t[0]), float(w_tux.t[0]))
    t_end = min(float(w_lt.t[-1]), float(w_tux.t[-1]))
    t_grid = np.linspace(t_start, t_end, 1000)
    yl = np.interp(t_grid, w_lt.t, v_lt)
    yt = np.interp(t_grid, w_tux.t, v_tux)
    diff = yt - yl

    rms_err = float(np.sqrt(np.mean(diff ** 2)))
    max_err = float(np.max(np.abs(diff)))
    ptp_lt = float(np.ptp(yl))
    ptp_tux = float(np.ptp(yt))
    dc_lt = float(np.mean(yl))
    dc_tux = float(np.mean(yt))
    scale = max(ptp_lt, abs(dc_lt), 1e-3)

    rep.update({
        "ok": True,
        "dc_lt": dc_lt,
        "dc_tux": dc_tux,
        "ptp_lt": ptp_lt,
        "ptp_tux": ptp_tux,
        "v_rms_err": rms_err,
        "v_max_err": max_err,
        "v_rel_err": rms_err / scale,
    })
    return rep
