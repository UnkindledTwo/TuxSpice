"""Behavioural template for operational amplifier (op-amp) clones.

Supports single, dual, and quad op-amps (5-pin standard, 6/7-pin with enable/shutdown
and optional SDCOM, single-supply or split-supply rail-to-rail).

Uses smooth tanh gain/slew limiting, C1 quadratic rail clamps (zero leakage in linear
operation), and a smooth Rout + short-circuit current-limited output stage so DC `.op`,
`.ac`, `.dc`, and `.tran` (including `startup`) converge reliably and fast in ngspice.
"""
import math
import re
from dataclasses import asdict, dataclass, field


@dataclass
class OpAmpParams:
    vos: float = 0.0            # V, input offset voltage (Vout = Vin+ + vos in follower)
    ib: float = 1e-9            # A, input bias current (> 0 flows into input pins)
    ios: float = 0.0            # A, input offset current (I_inp = ib + ios/2, I_inn = ib - ios/2)
    rin: float = 1e9            # Ohm, differential input resistance
    aol: float = 1e5            # V/V, open-loop DC voltage gain
    gbw: float = 1e6            # Hz, gain-bandwidth product (dominant pole)
    sr: float = 1e6             # V/s, slew rate
    voh_drop: float = 0.5       # V, positive output swing headroom below V+
    vol_drop: float = 0.5       # V, negative output swing headroom above V-
    isc: float = 25e-3          # A, output short-circuit current limit
    iq: float = 1e-3            # A, quiescent supply current per channel
    rout: float = 50.0          # Ohm, open-loop output resistance
    en_thresh: float = 1.2      # V, enable/shutdown threshold above reference (SDCOM/GND/V-)
    en_active_high: bool = True # True: enabled when V(en,ref) > en_thresh; False: active-low shdn
    iq_shdn: float = 1e-6       # A, quiescent supply current per channel in shutdown

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "OpAmpParams":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


Params = OpAmpParams


@dataclass
class OpAmpPinMap:
    vp: list[int] = field(default_factory=list)
    vn: list[int] = field(default_factory=list)
    gnd: list[int] = field(default_factory=list)
    sdcom: list[int] = field(default_factory=list)
    en: list[int] = field(default_factory=list)
    channels: dict[str, dict[str, int]] = field(default_factory=dict)
    extra: dict[str, list[int]] = field(default_factory=dict)
    unknown: list[tuple[int, str]] = field(default_factory=list)

    @property
    def has_en(self) -> bool:
        return bool(self.en) or any("en" in ch for ch in self.channels.values())

    @property
    def n_channels(self) -> int:
        return len(self.channels)

    def complete_channels(self) -> list[str]:
        return [ch for ch in sorted(self.channels)
                if all(k in self.channels[ch] for k in ("inp", "inn", "out"))]


# Regexes for op-amp pin classification (case-insensitive, stripped)
_VP_RX = re.compile(r"^(?:V\+|VCC|VDD|VS|\+VS|\+V|VP|VPOS|AVDD|AVCC)\d*$", re.I)
_VN_RX = re.compile(r"^(?:V-|VEE|VSS|-VS|-V|VN|VNEG|AVSS|AVEE)\d*$", re.I)
_GND_RX = re.compile(r"^(?:GND|AGND|DGND|SGND|EP|PAD)\d*$", re.I)
_SDCOM_RX = re.compile(r"^SDCOM$", re.I)

# Per-channel inputs/outputs: matches single (IN+, In-, OUT) and multi-channel (+INA, -INB, OUTC, IN+A, etc.)
_INP_RX = re.compile(r"^(?:\+IN([A-D1-4])?|IN\+([A-D1-4])?|IN([A-D1-4])\+|INP([A-D1-4])?|IP([A-D1-4])?)$", re.I)
_INN_RX = re.compile(r"^(?:-IN([A-D1-4])?|IN-([A-D1-4])?|IN([A-D1-4])-|INN([A-D1-4])?|IM([A-D1-4])?)$", re.I)
_OUT_RX = re.compile(r"^(?:V?OUT([A-D1-4])?|VO([A-D1-4])?)$", re.I)

# Enable / shutdown pins: shared or per-channel (_SDA, _SDB, SHDN, _SHDN, SHDN_L, SD, PD, EN, DIS)
_EN_RX = re.compile(
    r"^(?:_?SHDN(?:_L|#)?|_?SD|EN(?:ABLE)?|PD|DIS(?:ABLE)?|ON)([A-D1-4])?$",
    re.I,
)

# Extra recognized non-core op-amp pins (kept Hi-Z or referenced appropriately)
_EXTRA_RX = [
    ("vocm", re.compile(r"^(?:VOCM|VCM|VMID)$", re.I)),
    ("ref", re.compile(r"^REF\d*$", re.I)),
    ("comp", re.compile(r"^COMP\d*$", re.I)),
    ("fb", re.compile(r"^FB\d*$", re.I)),
    ("cmrr", re.compile(r"^CMRR$", re.I)),
    ("nc", re.compile(r"^NC\d*$", re.I)),
]


def _first_group(m: re.Match) -> str:
    for g in m.groups():
        if g:
            return g.upper()
    return ""


def default_en_active_high(pin_name: str) -> bool:
    """Guess enable polarity from the pin name before bench measurement.

    Active-low shutdown pins (`_SD`, `_SHDN`, `SHDN_L`, `SHDN#`) and `EN`/`ON`
    are enabled when HIGH (`True`). Plain `SD`, `SHDN`, `PD`, `DIS` are disabled
    when HIGH (`False`).
    """
    n = pin_name.upper().strip()
    if n.startswith(("_", "EN", "ON")) or n.endswith(("_L", "#")):
        return True
    if any(n.startswith(p) for p in ("SD", "SHDN", "PD", "DIS")):
        return False
    return True


def classify_opamp_pins(pins) -> OpAmpPinMap:
    """Classify `[(SpiceOrder, PinName)]` into an `OpAmpPinMap`."""
    pm = OpAmpPinMap()
    for order, raw_name in pins:
        name = (raw_name or "").strip()
        if not name:
            pm.unknown.append((order, raw_name))
            continue
        if _SDCOM_RX.match(name):
            pm.sdcom.append(order)
        elif _VP_RX.match(name):
            pm.vp.append(order)
        elif _VN_RX.match(name):
            pm.vn.append(order)
        elif _GND_RX.match(name):
            pm.gnd.append(order)
        elif m := _INP_RX.match(name):
            ch = _first_group(m)
            pm.channels.setdefault(ch, {})["inp"] = order
        elif m := _INN_RX.match(name):
            ch = _first_group(m)
            pm.channels.setdefault(ch, {})["inn"] = order
        elif m := _OUT_RX.match(name):
            ch = _first_group(m)
            pm.channels.setdefault(ch, {})["out"] = order
        elif m := _EN_RX.match(name):
            ch = _first_group(m)
            if ch:
                pm.channels.setdefault(ch, {})["en"] = order
            else:
                pm.en.append(order)
        else:
            matched = False
            for role, rx in _EXTRA_RX:
                if rx.match(name):
                    pm.extra.setdefault(role, []).append(order)
                    matched = True
                    break
            if not matched:
                pm.unknown.append((order, raw_name))

    # Single-supply op-amps sometimes name their negative rail GND
    if not pm.vn and pm.gnd:
        pm.vn = list(pm.gnd)

    return pm


def is_supported_opamp(pins) -> bool:
    """Return True if `pins` maps to at least one complete op-amp channel with supplies."""
    if not pins:
        return False
    pm = classify_opamp_pins(pins)
    return bool(pm.vp) and bool(pm.vn) and bool(pm.complete_channels())


def _g(x: float) -> str:
    return f"{x:.6g}"


def _sig(x: str) -> str:
    return f"(0.5*(1+tanh({x})))"


def render_opamp(name: str, pins, params: OpAmpParams) -> str:
    """Render an ngspice-friendly behavioural op-amp `.subckt` matching `pins` SpiceOrder."""
    if not pins:
        raise ValueError(f"{name}: empty pin list")
    pm = classify_opamp_pins(pins)
    chans = pm.complete_channels()
    if not pm.vp:
        raise ValueError(f"{name}: no V+ supply pin found in {pins}")
    if not pm.vn:
        raise ValueError(f"{name}: no V- supply pin found in {pins}")
    if not chans:
        raise ValueError(f"{name}: no complete (inp, inn, out) channel found in {pins}")

    nports = max(o for o, _ in pins)
    port = {o: f"p{o}" for o in range(1, nports + 1)}
    vp = port[pm.vp[0]]
    vn = port[pm.vn[0]]

    # Enable reference node: SDCOM if present, else GND (if distinct from vn), else vn
    if pm.sdcom:
        en_ref = port[pm.sdcom[0]]
    elif pm.gnd and port[pm.gnd[0]] != vn:
        en_ref = port[pm.gnd[0]]
    else:
        en_ref = vn

    # Sanitize parameters to safe physical ranges
    aol = max(float(params.aol), 10.0)
    gbw = max(float(params.gbw), 1.0)
    sr = max(float(params.sr), 1e2)
    rin = max(float(params.rin), 1e3)
    rout = max(float(params.rout), 0.1)
    isc = max(float(params.isc), 1e-5)
    iq = max(float(params.iq), 0.0)
    iq_shdn = max(float(params.iq_shdn), 0.0)
    voh_drop = max(float(params.voh_drop), 1e-4)
    vol_drop = max(float(params.vol_drop), 1e-4)
    vos = float(params.vos)
    ib = float(params.ib)
    ios = float(params.ios)

    rg = 1e6
    w_gbw = 2.0 * math.pi * gbw
    cg = aol / (rg * w_gbw)
    imax = sr * cg
    k_tanh = w_gbw / sr
    v_isc_scale = rout * isc

    lines = [
        f".subckt {name} " + " ".join(port[o] for o in range(1, nports + 1)),
        f"* TuxSpice behavioural clone of {name} (OpAmp, channels={len(chans)}, "
        f"Aol={_g(aol)}, GBW={_g(gbw)}, SR={_g(sr)})",
    ]

    # Tie duplicate supply / reference pins with 1m Ohm
    for lst in (pm.vp, pm.vn, pm.gnd, pm.sdcom, pm.en):
        for o in lst[1:]:
            if port[o] != port[lst[0]]:
                lines.append(f"R_tie{o} {port[lst[0]]} {port[o]} 1m")

    # High-Z bleeders on every port to prevent singular matrix on unconnected pins
    for o in range(1, nports + 1):
        if port[o] != vn:
            lines.append(f"R_hz{o} {port[o]} {vn} 1e11")

    # Mid-rail reference and smooth supply-present gate (helps .tran startup convergence)
    lines += [
        f"B_mid u_mid 0 V=0.5*(V({vp})+V({vn}))",
        f"B_sup u_sup 0 V={_sig(f'(V({vp},{vn})-0.4)/0.1')}",
    ]

    # Shared enable logic if a shared enable pin exists
    shared_en_node = None
    if pm.en:
        en_pin = port[pm.en[0]]
        # Weak pull resistor so a floating SD/SHDN pin defaults to enabled
        pull_dst = vp if params.en_active_high else en_ref
        lines.append(f"R_enpull {en_pin} {pull_dst} 1e7")
        v_en = f"V({en_pin},{en_ref})"
        en_arg = f"(({v_en})-({_g(params.en_thresh)}))/0.05" if params.en_active_high \
            else f"(({_g(params.en_thresh)})-({v_en}))/0.05"
        lines.append(f"B_en_sh u_en_sh 0 V=V(u_sup)*{_sig(en_arg)}")
        shared_en_node = "u_en_sh"

    pin_names_by_order = {o: n for o, n in pins}

    for idx, ch in enumerate(chans):
        sfx = f"_{ch.lower()}" if ch else ""
        cmap = pm.channels[ch]
        inp = port[cmap["inp"]]
        inn = port[cmap["inn"]]
        out = port[cmap["out"]]

        # Per-channel enable overrides shared enable if present
        if "en" in cmap:
            en_pin = port[cmap["en"]]
            act_hi = params.en_active_high
            pull_dst = vp if act_hi else en_ref
            lines.append(f"R_enpull{sfx} {en_pin} {pull_dst} 1e7")
            v_en = f"V({en_pin},{en_ref})"
            en_arg = f"(({v_en})-({_g(params.en_thresh)}))/0.05" if act_hi \
                else f"(({_g(params.en_thresh)})-({v_en}))/0.05"
            en_node = f"u_en{sfx}"
            lines.append(f"B_en{sfx} {en_node} 0 V=V(u_sup)*{_sig(en_arg)}")
            en_v = f"V({en_node})"
        elif shared_en_node:
            en_v = f"V({shared_en_node})"
        else:
            en_v = "V(u_sup)"

        lines.append(f"* --- channel {ch or '1'} ({pin_names_by_order.get(cmap['inp'], inp)}/"
                     f"{pin_names_by_order.get(cmap['inn'], inn)} -> {pin_names_by_order.get(cmap['out'], out)}) ---")

        # Input stage: offset voltage, differential resistance, bias currents
        ip = f"u_ip{sfx}"
        lines.append(f"V_os{sfx} {ip} {inp} {_g(vos)}")
        lines.append(f"R_in{sfx} {ip} {inn} {_g(rin)}")
        ib_p = ib + 0.5 * ios
        ib_n = ib - 0.5 * ios
        if abs(ib_p) > 0.0:
            lines.append(f"B_ibp{sfx} {inp} {vn} I={_g(ib_p)}*{en_v}")
        if abs(ib_n) > 0.0:
            lines.append(f"B_ibn{sfx} {inn} {vn} I={_g(ib_n)}*{en_v}")

        # Quiescent supply current (active vs shutdown)
        if iq > 0.0 or iq_shdn > 0.0:
            if pm.has_en:
                lines.append(
                    f"B_iq{sfx} {vp} {vn} I=V(u_sup)*({_g(iq_shdn)}+({_g(iq - iq_shdn)})*{en_v})"
                )
            else:
                lines.append(f"B_iq{sfx} {vp} {vn} I={_g(iq)}*V(u_sup)")

        # Gain + dominant pole + slew rate stage
        n1 = f"u_n1{sfx}"
        lines.append(f"R_g{sfx} {n1} u_mid {_g(rg)}")
        lines.append(f"C_g{sfx} {n1} u_mid {_g(cg)}")
        lines.append(
            f"B_gm{sfx} u_mid {n1} I={en_v}*{_g(imax)}*tanh((V({ip})-V({inn}))*{_g(k_tanh)})"
            f"-(1-{en_v})*(V({n1})-V(u_mid))/1e3"
        )

        # C1 quadratic rail clamps (zero leakage in linear range, smooth 1 mV knee)
        v_hi = f"(V({vp})-{_g(voh_drop)})"
        v_lo = f"(V({vn})+{_g(vol_drop)})"
        dh = f"(V({n1})-{v_hi})"
        dl = f"({v_lo}-V({n1}))"
        lines.append(
            f"B_clmp{sfx} {n1} u_mid I=(({dh})>0 ? 10*({dh})*({dh})/(({dh})+1e-3) : 0)"
            f"-(({dl})>0 ? 10*({dl})*({dl})/(({dl})+1e-3) : 0)"
        )

        # Smooth output stage: Rout + tanh current limit, sourcing from V+ and sinking to V-
        # Use 1e-18 floor (1 nA) so quiescent current of micropower op-amps is unaffected
        i_raw = f"({_g(isc)}*tanh((V({n1})-V({out}))/{_g(v_isc_scale)}))"
        i_mag = f"sqrt(({i_raw})**2+1e-18)"
        lines.append(f"B_src{sfx} {vp} {out} I={en_v}*0.5*(({i_raw})+{i_mag})")
        lines.append(f"B_snk{sfx} {out} {vn} I={en_v}*0.5*({i_mag}-({i_raw}))")

    lines.append(f".ends {name}")
    return "\n".join(lines) + "\n"


subckt = render_opamp
