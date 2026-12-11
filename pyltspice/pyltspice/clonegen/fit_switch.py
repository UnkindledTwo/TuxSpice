"""Fit the analog switch / multiplexer template (`switch.py`) to an encrypted part
by running standalone black-box benches in LTspice under Wine.

Benches:
  truth     steps digital control inputs through candidate states while biasing each
            signal pin at a unique voltage through R_probe, discovering connected
            pairs, boolean truth table, ron, roff, and iq automatically.
  vth       slowly ramps one active control pin from 0 to Vhi to measure logic threshold.
  tsw       steps one active control pin with 1 ns edges to measure t_on and t_off.

Measurements are saved alongside the clone (`<model_file>.json` in `config.CLONE_DIR`)
so template changes can be re-rendered without re-running LTspice.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import re

import numpy as np

from .. import config
from ..sim import spicenum
from . import bench as B
from . import ltspice, switch


def _sat(x: float, lo: float, hi: float) -> float:
    return min(max(x, lo), hi)


def pick_example(part) -> Path | None:
    """Pick the best example `.asc` for `part`, preferring a dedicated matching example."""
    examples = part["examples"] if isinstance(part, dict) else getattr(part, "examples", [])
    if not examples:
        return None
    sub = (part["subckt"] if isinstance(part, dict) else getattr(part, "subckt", "")).split()[0].lower()
    mf_stem = Path(part["model_file"] if isinstance(part, dict) else getattr(part, "model_file", "")).stem.lower()

    def score(rel: str):
        p = config.EXAMPLES_DIR / rel
        stem = p.stem.lower()
        exact = 0 if stem in (sub, mf_stem) else (1 if sub and sub in stem else 2)
        return (exact, len(rel), rel)

    ranked = sorted(examples, key=score)
    for rel in ranked:
        p = config.EXAMPLES_DIR / rel
        if p.exists():
            # Prefer a .tran example if available
            try:
                txt = p.read_text(encoding="latin-1", errors="ignore")
                if re.search(r"(?i)\.tran\b", txt):
                    return p
            except OSError:
                pass
    p0 = config.EXAMPLES_DIR / ranked[0]
    return p0 if p0.exists() else None


def _parse_params(lines: list[str]) -> dict[str, float]:
    out = {}
    for l in lines:
        if l.lower().startswith(".param"):
            for m in re.finditer(r"([A-Za-z_]\w*)\s*=\s*([^\s,]+)", l[6:]):
                v = spicenum.parse(m.group(2))
                if v is not None:
                    out[m.group(1).lower()] = v
    return out


def _eval_vspec(tok: list[str], params: dict[str, float]) -> float | None:
    if len(tok) < 4:
        return None
    rest = " ".join(tok[3:]).strip()
    m = re.match(r"(?i)^(?:DC\s+)?(\{[^}]+\}|[^\s(]+)$", rest)
    if m:
        s = m.group(1).strip()
        if s.startswith("{") and s.endswith("}"):
            expr = s[1:-1].strip().lower()
            sign = -1.0 if expr.startswith("-") else 1.0
            key = expr.lstrip("+-").strip()
            if key in params:
                return sign * params[key]
            return None
        return spicenum.parse(s)
    # PULSE(v1 v2 ...) -> take max(v1, v2)
    m = re.match(r"(?i)^PULSE\s*\(\s*([^\s,]+)\s+([^\s,]+)", rest)
    if m:
        v1, v2 = spicenum.parse(m.group(1)), spicenum.parse(m.group(2))
        if v1 is not None and v2 is not None:
            return max(v1, v2)
    return None


def infer_supplies(part, asc: Path | None = None) -> dict[str, float]:
    """Infer nominal VDD, VSS, VL, and logic high VHI for `part`."""
    pins = part["pins"] if isinstance(part, dict) else part.pins
    desc = part["description"] if isinstance(part, dict) else getattr(part, "description", "")
    subckt = part["subckt"] if isinstance(part, dict) else part.subckt
    cls = switch.classify_pins(pins)
    has_vss = bool(cls["vss"])
    has_vl = bool(cls["vl"])

    vdd, vss, vl, vhi = None, None, None, None

    # 1. Inspect the part's own example circuit if available
    asc_path = asc or pick_example(part)
    if asc_path and asc_path.exists():
        try:
            ex = B.load_example(asc_path, subckt, pins)
        except Exception:
            ex = None
        if ex is not None:
            params = _parse_params(ex.lines)

            def dc_at(pin_list):
                for order, _ in pin_list:
                    nd = ex.nodes[order - 1]
                    if nd == "0":
                        continue
                    for _, tok in ex.elements_on(nd, "V"):
                        if tok[1].lower() == nd.lower() and tok[2] == "0":
                            v = _eval_vspec(tok, params)
                            if v is not None:
                                return v
                        elif tok[2].lower() == nd.lower() and tok[1] == "0":
                            v = _eval_vspec(tok, params)
                            if v is not None:
                                return -v
                return None

            vdd = dc_at(cls["vdd"])
            if has_vss:
                vss = dc_at(cls["vss"])
            if has_vl:
                vl = dc_at(cls["vl"])
            vhi = dc_at(cls["ctrl"])

    # 2. Fallback to description hints
    if vdd is None:
        if re.search(r"(?:±|\+/-)\s*15\s*V", desc, re.I):
            vdd = 15.0
            if has_vss and vss is None:
                vss = -15.0
        elif re.search(r"(?:±|\+/-)\s*5\s*V", desc, re.I):
            vdd = 5.0
            if has_vss and vss is None:
                vss = -5.0
        elif re.search(r"\+?12\s*V", desc, re.I):
            vdd = 12.0
        elif re.search(r"\b1\.8\s*V\b", desc, re.I):
            vdd = 1.8
        elif re.search(r"\b3\.3\s*V\b", desc, re.I):
            vdd = 3.3
        else:
            vdd = 5.0

    if vdd <= 0.5:
        vdd = 5.0
    if has_vss:
        if vss is None:
            vss = -min(vdd, 5.0)
    else:
        vss = 0.0

    if has_vl:
        if vl is None or vl <= 0.5:
            vl = min(3.3, vdd)
    else:
        vl = 0.0

    if vhi is None or vhi <= 0.5:
        vhi = vl if (has_vl and vl > 0.5) else min(3.3, vdd)
    vhi = _sat(vhi, 1.2, max(vdd, 1.8))

    return {"vdd": float(vdd), "vss": float(vss), "vl": float(vl), "vhi": float(vhi)}


def _signal_biases(n: int, supplies: dict[str, float]) -> list[float]:
    """Generate `n` distinct, non-uniformly spaced bias voltages safely within the rails."""
    vdd, vss = supplies["vdd"], supplies["vss"]
    if vss < -1.0:
        v_lo = max(-2.0, vss + 1.0)
        v_hi = min(2.0, vdd - 1.0)
    else:
        v_lo = 0.15 * vdd
        v_hi = 0.85 * vdd
    if n <= 1:
        return [0.5 * (v_lo + v_hi)]
    # Strictly increasing with deterministic non-uniform jitter so pairwise diffs don't collide
    raw = [k + 0.18 * (((k * 7 + 3) % 11) / 10.0) for k in range(n)]
    r0, r1 = raw[0], raw[-1]
    return [v_lo + (v_hi - v_lo) * (r - r0) / (r1 - r0) for r in raw]


def _control_states(n_ctrl: int) -> tuple[list[tuple[int, ...]], bool]:
    """Return `(states, exhaustive)`. Exhaustive for `n_ctrl <= 6`, else 1-hot/1-cold."""
    if n_ctrl <= 6:
        states = [tuple((s >> b) & 1 for b in range(n_ctrl)) for s in range(1 << n_ctrl)]
        return states, True
    states = [tuple(0 for _ in range(n_ctrl)), tuple(1 for _ in range(n_ctrl))]
    for b in range(n_ctrl):
        states.append(tuple(1 if i == b else 0 for i in range(n_ctrl)))
    for b in range(n_ctrl):
        states.append(tuple(0 if i == b else 1 for i in range(n_ctrl)))
    return states, False


def _pwl_for_bits(bits: list[int], vhi: float, t_step: float, t_edge: float = 50e-9) -> str:
    pts = [f"0 {vhi if bits[0] else 0:.6g}"]
    for i in range(1, len(bits)):
        if bits[i] != bits[i - 1]:
            t0 = i * t_step
            v_prev = vhi if bits[i - 1] else 0.0
            v_next = vhi if bits[i] else 0.0
            pts.append(f"{t0:.6g} {v_prev:.6g}")
            pts.append(f"{t0 + t_edge:.6g} {v_next:.6g}")
    t_end = len(bits) * t_step
    pts.append(f"{t_end:.6g} {vhi if bits[-1] else 0:.6g}")
    return "PWL(" + " ".join(pts) + ")"


def _part_fields(part):
    if isinstance(part, dict):
        return part["model_file"], part["subckt"], part["pins"]
    return part.model_file, part.subckt, part.pins


def _supply_lines(cls, supplies: dict[str, float]) -> tuple[list[str], dict[int, str], str]:
    """Build power supply lines and port->node map for supply/ground pins."""
    lines = []
    node_map: dict[int, str] = {}
    g = "0"
    for o, _ in cls["gnd"]:
        node_map[o] = "0"
    if cls["vdd"]:
        lines.append(f"Vdd vdd_n 0 {supplies['vdd']:.6g}")
        for o, _ in cls["vdd"]:
            node_map[o] = "vdd_n"
    if cls["vss"]:
        lines.append(f"Vss vss_n 0 {supplies['vss']:.6g}")
        for o, _ in cls["vss"]:
            node_map[o] = "vss_n"
        if not cls["gnd"]:
            g = "vss_n"
    if cls["vl"]:
        lines.append(f"Vvl vl_n 0 {supplies['vl']:.6g}")
        for o, _ in cls["vl"]:
            node_map[o] = "vl_n"
    return lines, node_map, g


def _inst_line(subckt: str, pins, node_map: dict[int, str]) -> str:
    nports = max(o for o, _ in pins)
    ports = [node_map.get(o, f"nc_{o}") for o in range(1, nports + 1)]
    return f"XU1 {' '.join(ports)} {subckt}"


def build_truth_bench(part, supplies: dict[str, float], r_probe: float = 100.0,
                      t_step: float = 20e-6):
    """Build a standalone LTspice netlist probing digital control states."""
    model_file, subckt, pins = _part_fields(part)
    cls = switch.classify_pins(pins)
    ctrl_pins = cls["ctrl"]
    sig_pins = cls["signal"]
    states, exhaustive = _control_states(len(ctrl_pins))
    v_bias = _signal_biases(len(sig_pins), supplies)

    lines = [f"* Truth-table bench for {subckt}"]
    sup_lines, node_map, g = _supply_lines(cls, supplies)
    lines += sup_lines

    for idx, (order, _) in enumerate(ctrl_pins):
        nd = f"ctrl_{order}"
        node_map[order] = nd
        bits = [st[idx] for st in states]
        lines.append(f"Vctrl_{order} {nd} {g} {_pwl_for_bits(bits, supplies['vhi'], t_step)}")

    save_nodes = []
    for idx, (order, _) in enumerate(sig_pins):
        nd = f"sig_{order}"
        node_map[order] = nd
        vb = v_bias[idx]
        lines.append(f"Vbias_{order} vb_{order} 0 {vb:.6g}")
        lines.append(f"Rprb_{order} vb_{order} {nd} {r_probe:.6g}")
        save_nodes.append(f"V({nd})")

    for order, _ in cls["other"]:
        nd = f"oth_{order}"
        node_map[order] = nd
        lines.append(f"Roth_{order} {nd} 0 100k")

    lines.append(_inst_line(subckt, pins, node_map))
    if cls["vdd"]:
        save_nodes.append("I(Vdd)")
    t_stop = len(states) * t_step
    lines.append(f".tran 0 {t_stop:.6g} 0")
    lines.append(".save " + " ".join(save_nodes))
    lines.append(f".lib {model_file}")
    lines.append(".end")

    return "\n".join(lines) + "\n", states, exhaustive, v_bias, ctrl_pins, sig_pins


def _simplify_exhaustive(on_states: set[tuple[int, ...]], ctrl_orders: list[int]) -> list[dict[int, int]]:
    """Simplify an ON-set of boolean tuples into minimal product-term dicts `{ctrl_order: 0|1}`."""
    if not on_states:
        return []
    m = len(ctrl_orders)
    # Fast path: check if on_states is a single cube (covers SPST, SPDT, all muxes)
    fixed = {}
    dc_count = 0
    for b in range(m):
        vals = {st[b] for st in on_states}
        if len(vals) == 1:
            fixed[ctrl_orders[b]] = next(iter(vals))
        else:
            dc_count += 1
    if len(on_states) == (1 << dc_count):
        return [fixed]

    # General path: iterative cube merging (Quine-McCluskey prime implicants)
    cubes: set[tuple[int | None, ...]] = {tuple(st) for st in on_states}
    primes: set[tuple[int | None, ...]] = set()
    while cubes:
        merged: set[tuple[int | None, ...]] = set()
        used: set[tuple[int | None, ...]] = set()
        clist = sorted(cubes, key=lambda c: tuple(-1 if x is None else x for x in c))
        for i in range(len(clist)):
            for j in range(i + 1, len(clist)):
                a, b = clist[i], clist[j]
                diffs = [k for k in range(m) if a[k] != b[k]]
                if len(diffs) == 1 and a[diffs[0]] is not None and b[diffs[0]] is not None:
                    used.add(a)
                    used.add(b)
                    c = list(a)
                    c[diffs[0]] = None
                    merged.add(tuple(c))
        primes |= (cubes - used)
        cubes = merged

    # Greedy set cover of on_states by primes
    uncovered = set(on_states)
    chosen = []
    while uncovered:
        def covers(cube, st):
            return all(c is None or c == s for c, s in zip(cube, st))
        best = max(primes, key=lambda c: (sum(1 for st in uncovered if covers(c, st)),
                                          sum(1 for x in c if x is None)))
        chosen.append(best)
        uncovered = {st for st in uncovered if not covers(best, st)}

    return [{ctrl_orders[b]: int(val) for b, val in enumerate(c) if val is not None}
            for c in chosen]


def _simplify_wide(on_indices: set[int], states: list[tuple[int, ...]],
                   ctrl_orders: list[int]) -> list[dict[int, int]]:
    """Infer single-control condition from all-0, all-1, 1-hot, and 1-cold probes."""
    n_ctrl = len(ctrl_orders)
    on_0 = 0 in on_indices
    on_1 = 1 in on_indices
    # 1-hot indices are 2 .. 2+n_ctrl-1; 1-cold indices are 2+n_ctrl .. 2+2*n_ctrl-1
    if not on_0 and on_1:
        for b in range(n_ctrl):
            if (2 + b) in on_indices and (2 + n_ctrl + b) not in on_indices:
                return [{ctrl_orders[b]: 1}]
    elif on_0 and not on_1:
        for b in range(n_ctrl):
            if (2 + b) not in on_indices and (2 + n_ctrl + b) in on_indices:
                return [{ctrl_orders[b]: 0}]
    # Fallback: emit explicit cubes for observed states
    return [{ctrl_orders[b]: states[i][b] for b in range(n_ctrl)} for i in sorted(on_indices)]


def extract_truth_table(plot, states, exhaustive: bool, v_bias: list[float],
                        ctrl_pins, sig_pins, r_probe: float = 100.0,
                        t_step: float = 20e-6) -> dict:
    """Extract switch channels, `ron`, `roff`, and `iq` from the truth-table `.tran` plot."""
    t = np.real(plot.x)
    n_sig = len(sig_pins)
    sig_orders = [o for o, _ in sig_pins]
    ctrl_orders = [o for o, _ in ctrl_pins]

    waves = []
    for o in sig_orders:
        v = plot.get(f"V(sig_{o})")
        if v is None:
            v = plot.get(f"v(sig_{o})")
        if v is None:
            raise RuntimeError(f"Missing waveform V(sig_{o}) in truth bench")
        waves.append(np.real(v))

    dv_min = min(abs(v_bias[i] - v_bias[j]) for i in range(n_sig) for j in range(i + 1, n_sig))
    i_thresh = max(1e-6, dv_min / (2.0 * r_probe + 10000.0))

    pair_states: dict[tuple[int, int], set[int]] = {}
    pair_rons: dict[tuple[int, int], list[float]] = {}
    off_currents: list[float] = []

    for s_idx in range(len(states)):
        ts = (s_idx + 0.85) * t_step
        vs = [float(np.interp(ts, t, w)) for w in waves]
        currents = [(v_bias[k] - vs[k]) / r_probe for k in range(n_sig)]
        active = [k for k in range(n_sig) if abs(currents[k]) > i_thresh]

        candidates = []
        for ii in range(len(active)):
            for jj in range(ii + 1, len(active)):
                i, j = active[ii], active[jj]
                dv_b = v_bias[i] - v_bias[j]
                sign = 1.0 if dv_b > 0 else -1.0
                if sign * currents[i] <= 0 or sign * currents[j] >= 0:
                    continue
                imax = max(abs(currents[i]), abs(currents[j]))
                kcl_err = abs(currents[i] + currents[j]) / imax
                if kcl_err > 0.20:
                    continue
                mid_err = abs(0.5 * (vs[i] + vs[j]) - 0.5 * (v_bias[i] + v_bias[j])) / max(abs(dv_b), 1e-3)
                if mid_err > 0.20:
                    continue
                v_drop = sign * (vs[i] - vs[j])
                if v_drop < -5e-3:
                    continue
                i_avg = 0.5 * (abs(currents[i]) + abs(currents[j]))
                ron_ij = max(v_drop, 1e-4) / i_avg
                candidates.append((kcl_err + mid_err, i, j, ron_ij))

        candidates.sort(key=lambda x: x[0])
        matched = set()
        for _, i, j, ron_ij in candidates:
            if i in matched or j in matched:
                continue
            matched.add(i)
            matched.add(j)
            key = (sig_orders[i], sig_orders[j]) if sig_orders[i] < sig_orders[j] else (sig_orders[j], sig_orders[i])
            pair_states.setdefault(key, set()).add(s_idx)
            pair_rons.setdefault(key, []).append(ron_ij)

        for k in range(n_sig):
            if k not in matched:
                off_currents.append(abs(currents[k]))

    channels = []
    all_rons = []
    for (pa, pb), s_indices in sorted(pair_states.items()):
        med_ron = float(np.median(pair_rons[(pa, pb)]))
        all_rons.append(med_ron)
        if exhaustive:
            on_set = {states[i] for i in s_indices}
            conds = _simplify_exhaustive(on_set, ctrl_orders)
        else:
            conds = _simplify_wide(s_indices, states, ctrl_orders)
        for cond in conds:
            channels.append({
                "pin_a": pa,
                "pin_b": pb,
                "cond": {str(k): int(v) for k, v in sorted(cond.items())},
                "ron": med_ron,
            })

    ron = float(np.median(all_rons)) if all_rons else 10.0
    if off_currents:
        i_off_med = float(np.median(off_currents))
        dv_span = max(v_bias) - min(v_bias)
        roff = _sat(dv_span / max(i_off_med, 1e-12), 1e6, 1e10) if i_off_med > 1e-8 else 1e9
    else:
        roff = 1e9

    iq = 1e-6
    ivdd = plot.get("I(Vdd)")
    if ivdd is None:
        ivdd = plot.get("i(vdd)")
    if ivdd is not None and len(ivdd) > 5:
        iq_meas = float(np.median(np.abs(np.real(ivdd))))
        if 1e-10 <= iq_meas <= 0.1:
            iq = iq_meas

    return {
        "channels": channels,
        "ron": ron,
        "roff": roff,
        "iq": iq,
    }


def _pick_probe_channel(channels: list[dict], ctrl_pins) -> tuple[dict, int] | None:
    """Pick a representative channel and a control pin to sweep for `vth` and `t_sw`."""
    ctrl_names = {o: n.upper() for o, n in ctrl_pins}
    for ch in channels:
        cond = {int(k): int(v) for k, v in ch.get("cond", {}).items()}
        if not cond:
            continue
        # Prefer IN / SEL / A* over EN so switching time reflects signal path switching
        non_en = [c for c in cond if not re.match(r"^(_?EN|INH)", ctrl_names.get(c, ""))]
        c = non_en[0] if non_en else next(iter(cond))
        return ch, c
    return None


def build_dyn_benches(part, supplies: dict[str, float], channel: dict, toggle_ctrl: int,
                      r_load: float = 100.0):
    """Build `(vth_netlist, tsw_netlist)` for threshold and switching-time measurement."""
    model_file, subckt, pins = _part_fields(part)
    cls = switch.classify_pins(pins)
    cond = {int(k): int(v) for k, v in channel["cond"].items()}
    req_lvl = cond[toggle_ctrl]
    pa, pb = int(channel["pin_a"]), int(channel["pin_b"])
    vhi = supplies["vhi"]
    v_sig = min(1.0, 0.5 * supplies["vdd"])

    def _base(ctrl_spec: str, t_stop: float, title: str) -> str:
        lines = [f"* {title} for {subckt}"]
        sup_lines, node_map, g = _supply_lines(cls, supplies)
        lines += sup_lines
        for order, _ in cls["ctrl"]:
            nd = f"ctrl_{order}"
            node_map[order] = nd
            if order == toggle_ctrl:
                lines.append(f"Vctrl_{order} {nd} {g} {ctrl_spec}")
            else:
                lvl = cond.get(order, 0)
                lines.append(f"Vctrl_{order} {nd} {g} {vhi if lvl else 0:.6g}")
        for order, _ in cls["signal"]:
            nd = f"sig_{order}"
            node_map[order] = nd
            if order == pa:
                lines.append(f"Vsig_a vsig_a 0 {v_sig:.6g}")
                lines.append(f"Rsig_a vsig_a {nd} {r_load:.6g}")
            elif order == pb:
                lines.append(f"Rsig_b {nd} 0 {r_load:.6g}")
            else:
                lines.append(f"Rsig_{order} {nd} 0 100k")
        for order, _ in cls["other"]:
            nd = f"oth_{order}"
            node_map[order] = nd
            lines.append(f"Roth_{order} {nd} 0 100k")
        lines.append(_inst_line(subckt, pins, node_map))
        lines.append(f".tran 0 {t_stop:.6g} 0")
        lines.append(f".save V(ctrl_{toggle_ctrl}) V(sig_{pb})")
        lines.append(f".lib {model_file}")
        lines.append(".end")
        return "\n".join(lines) + "\n"

    # vth: slow 0 -> vhi ramp over 50 us
    vth_net = _base(f"PWL(0 0 50u {vhi:.6g})", 50e-6, "Threshold bench")
    # tsw: OFF -> ON -> OFF with 1 ns edges at t=5us and t=10us
    v_off, v_on = (0.0, vhi) if req_lvl == 1 else (vhi, 0.0)
    tsw_spec = f"PWL(0 {v_off:.6g} 5u {v_off:.6g} 5.001u {v_on:.6g} 10u {v_on:.6g} 10.001u {v_off:.6g} 15u {v_off:.6g})"
    tsw_net = _base(tsw_spec, 15e-6, "Switching time bench")
    return vth_net, tsw_net


def measure_vth(plot, toggle_ctrl: int, pin_b: int) -> dict:
    t = np.real(plot.x)
    vc = plot.get(f"V(ctrl_{toggle_ctrl})")
    if vc is None:
        vc = plot.get(f"v(ctrl_{toggle_ctrl})")
    vb = plot.get(f"V(sig_{pin_b})")
    if vb is None:
        vb = plot.get(f"v(sig_{pin_b})")
    if vc is None or vb is None or len(t) < 10:
        return {}
    vc, vb = np.real(vc), np.real(vb)
    v_lo, v_hi = float(np.percentile(vb, 2)), float(np.percentile(vb, 98))
    if v_hi - v_lo < 0.02:
        return {}
    mid = 0.5 * (v_lo + v_hi)
    # Find crossing of mid
    diff = vb - mid
    cross = np.nonzero(diff[:-1] * diff[1:] <= 0)[0]
    if len(cross) == 0:
        return {}
    k = int(cross[0])
    frac = abs(diff[k]) / max(abs(diff[k]) + abs(diff[k + 1]), 1e-12)
    vth = float(vc[k] + frac * (vc[k + 1] - vc[k]))
    if 0.1 <= vth <= float(np.max(vc)) - 0.05:
        return {"vth": vth}
    return {}


def measure_tsw(plot, pin_b: int) -> dict:
    t = np.real(plot.x)
    vb = plot.get(f"V(sig_{pin_b})")
    if vb is None:
        vb = plot.get(f"v(sig_{pin_b})")
    if vb is None or len(t) < 20:
        return {}
    vb = np.real(vb)
    v_off = float(np.median(vb[(t >= 2e-6) & (t <= 4.5e-6)]))
    v_on = float(np.median(vb[(t >= 7e-6) & (t <= 9.5e-6)]))
    if v_on - v_off < 0.02:
        return {}
    mid = 0.5 * (v_off + v_on)
    out = {}
    # Rising edge after t = 5.0005 us
    m_on = t >= 5.0005e-6
    t_on_w, v_on_w = t[m_on], vb[m_on]
    idx = np.nonzero(v_on_w >= mid)[0]
    if len(idx) > 0:
        k = int(idx[0])
        if k > 0 and v_on_w[k] != v_on_w[k - 1]:
            tc = t_on_w[k - 1] + (mid - v_on_w[k - 1]) * (t_on_w[k] - t_on_w[k - 1]) / (v_on_w[k] - v_on_w[k - 1])
        else:
            tc = t_on_w[k]
        dt = float(tc - 5.0005e-6)
        if 0.0 < dt < 4e-6:
            out["t_on"] = _sat(dt, 1e-9, 1e-4)

    # Falling edge after t = 10.0005 us
    m_off = t >= 10.0005e-6
    t_off_w, v_off_w = t[m_off], vb[m_off]
    idx = np.nonzero(v_off_w <= mid)[0]
    if len(idx) > 0:
        k = int(idx[0])
        if k > 0 and v_off_w[k] != v_off_w[k - 1]:
            tc = t_off_w[k - 1] + (mid - v_off_w[k - 1]) * (t_off_w[k] - t_off_w[k - 1]) / (v_off_w[k] - v_off_w[k - 1])
        else:
            tc = t_off_w[k]
        dt = float(tc - 10.0005e-6)
        if 0.0 < dt < 4e-6:
            out["t_off"] = _sat(dt, 1e-9, 1e-4)
    return out


def characterize_switch(part, log=print, timeout: float = 30.0) -> dict:
    """Run black-box LTspice benches for `part` and return a measurements dict."""
    if not switch.is_analog_switch(part):
        raise ValueError(f"{_part_fields(part)[0]} is not an analog switch/mux")
    model_file, subckt, pins = _part_fields(part)
    supplies = infer_supplies(part)
    net, states, exhaustive, v_bias, ctrl_pins, sig_pins = build_truth_bench(part, supplies)
    r = ltspice.run(B.ltspice_ascii(net), name=f"{Path(model_file).stem}_truth", timeout=timeout)
    if not r.ok or r.plot("tran") is None:
        raise RuntimeError(f"LTspice truth bench failed for {subckt}: {r.log[-300:]}")
    truth = extract_truth_table(r.plot("tran"), states, exhaustive, v_bias, ctrl_pins, sig_pins)
    meas: dict = {
        "model_file": model_file,
        "subckt": subckt,
        "supplies": supplies,
        "truth": truth,
    }
    log(f"  truth ({r.seconds:.1f}s): {len(truth['channels'])} ch, ron={truth['ron']:.3g} Ohm, "
        f"roff={truth['roff']:.2g} Ohm, iq={truth['iq']:.2g} A")

    probe = _pick_probe_channel(truth["channels"], ctrl_pins)
    if probe is not None:
        ch0, toggle_ctrl = probe
        vth_net, tsw_net = build_dyn_benches(part, supplies, ch0, toggle_ctrl)
        stem = Path(model_file).stem
        with ThreadPoolExecutor(2) as pool:
            f_vth = pool.submit(ltspice.run, B.ltspice_ascii(vth_net), f"{stem}_vth", timeout)
            f_tsw = pool.submit(ltspice.run, B.ltspice_ascii(tsw_net), f"{stem}_tsw", timeout)
            r_vth, r_tsw = f_vth.result(), f_tsw.result()
        if r_vth.ok and r_vth.plot("tran") is not None:
            meas["vth"] = measure_vth(r_vth.plot("tran"), toggle_ctrl, int(ch0["pin_b"]))
            log(f"  vth ({r_vth.seconds:.1f}s): {meas['vth']}")
        if r_tsw.ok and r_tsw.plot("tran") is not None:
            meas["tsw"] = measure_tsw(r_tsw.plot("tran"), int(ch0["pin_b"]))
            log(f"  tsw ({r_tsw.seconds:.1f}s): {meas['tsw']}")

    return meas


def params_from(meas: dict) -> switch.SwitchParams:
    """Build `switch.SwitchParams` from stored measurements."""
    truth = meas.get("truth", {})
    chans = [switch.Channel.from_json(c) for c in truth.get("channels", [])]
    p = switch.SwitchParams(channels=chans)
    if truth.get("ron"):
        p.ron = _sat(float(truth["ron"]), 1e-2, 1e5)
    if truth.get("roff"):
        p.roff = _sat(float(truth["roff"]), 1e5, 1e11)
    if truth.get("iq") is not None:
        p.iq = _sat(float(truth["iq"]), 0.0, 0.1)

    vth = meas.get("vth", {}).get("vth")
    if vth:
        p.vth = float(vth)
        p.vwidth = _sat(min(0.05, p.vth / 12.0), 0.005, 0.1)

    tsw = meas.get("tsw", {})
    if tsw.get("t_on"):
        p.t_on = _sat(float(tsw["t_on"]), 1e-9, 1e-4)
    if tsw.get("t_off"):
        p.t_off = _sat(float(tsw["t_off"]), 1e-9, 1e-4)
    elif tsw.get("t_on"):
        p.t_off = max(0.7 * p.t_on, 1e-9)

    return p


def write_switch_clone(part, meas: dict, dest: Path | None = None) -> Path:
    """Render and write `.sub` and `.sub.json` for `part` into `config.CLONE_DIR`."""
    model_file, subckt, pins = _part_fields(part)
    prm = params_from(meas)
    name = subckt.split()[0]
    dest = dest or (config.CLONE_DIR / model_file)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(switch.render_switch(name, pins, prm))
    dest.with_suffix(dest.suffix + ".json").write_text(
        json.dumps({"measurements": meas, "params": prm.to_json()}, indent=1, default=float)
    )
    return dest


def fit_switch(part, dest: Path | None = None, log=print, timeout: float = 30.0):
    """Characterize `part` in LTspice, fit `SwitchParams`, and write its clone."""
    meas = characterize_switch(part, log=log, timeout=timeout)
    prm = params_from(meas)
    path = write_switch_clone(part, meas, dest=dest)
    return meas, prm, path


def compare_switch(part, asc: Path | None = None, timeout: float = 30.0) -> dict:
    """Run `part`'s example `.asc` in LTspice and TuxSpice (ngspice) and compare waveforms."""
    _, subckt, pins = _part_fields(part)
    asc_path = asc or pick_example(part)
    if asc_path is None or not asc_path.exists():
        raise FileNotFoundError(f"No example .asc found for {subckt}")
    ex = B.load_example(asc_path, subckt, pins)
    if ex is None:
        raise ValueError(f"{subckt} not found in {asc_path.name}")

    w_lt = B.run_lt(ex, timeout=timeout)
    w_tux = B.run_tux(ex, timeout=timeout)

    res: dict = {
        "example": str(asc_path.name),
        "lt_ok": w_lt.ok,
        "tux_ok": w_tux.ok,
        "lt_s": round(w_lt.seconds, 3),
        "tux_s": round(w_tux.seconds, 3),
        "nodes": {},
        "max_rmse": float("nan"),
        "max_rel_rmse": float("nan"),
    }
    if not (w_lt.ok and w_tux.ok) or len(w_lt.t) < 2 or len(w_tux.t) < 2:
        if not w_lt.ok:
            res["lt_err"] = w_lt.log[-200:]
        if not w_tux.ok:
            res["tux_err"] = w_tux.log[-200:]
        return res

    t_end = min(float(w_lt.t[-1]), float(w_tux.t[-1]))
    t_grid = np.linspace(0.0, t_end, 2000)

    cls = switch.classify_pins(pins)
    sig_nodes = sorted({
        ex.nodes[o - 1] for o, _ in cls["signal"]
        if ex.nodes[o - 1] != "0" and not ex.nodes[o - 1].upper().startswith("NC_")
    })

    rmses, rel_rmses = [], []
    for nd in sig_nodes:
        v_lt = B.resample(w_lt, f"V({nd})", t_grid)
        v_tux = B.resample(w_tux, f"V({nd})", t_grid)
        if v_lt is None or v_tux is None:
            continue
        diff = v_tux - v_lt
        rmse = float(np.sqrt(np.mean(diff ** 2)))
        max_abs = float(np.max(np.abs(diff)))
        scale = max(float(np.ptp(v_lt)), float(np.max(np.abs(v_lt))), 1.0)
        rel = rmse / scale
        res["nodes"][nd] = {
            "rmse": round(rmse, 6),
            "max_abs": round(max_abs, 6),
            "rel_rmse": round(rel, 6),
        }
        rmses.append(rmse)
        rel_rmses.append(rel)

    if rmses:
        res["max_rmse"] = round(max(rmses), 6)
        res["max_rel_rmse"] = round(max(rel_rmses), 6)
    return res
