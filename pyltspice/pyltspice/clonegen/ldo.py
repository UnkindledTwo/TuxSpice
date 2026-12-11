"""Behavioural template for single-channel linear / low-dropout (LDO) regulators.

Supports all three single-channel LDO topologies and both polarities (+1 / -1):
  fixed  regulates pol*V(sense or vout, g) to vref
  adj    regulates pol*V(fb or sense, g) to vref
  set    sources pol*iset into SET (clamped below |V(in, set)|) and regulates
         V(sense or vout) to follow V(SET), including floating LDOs with no GND pin

Uses smooth tanh/smin/smax transitions and a dominant-pole + LHP-zero error amp
with no switching clock for fast, robust ngspice convergence.
"""
from dataclasses import asdict, dataclass

from ..sim.adevices import _latch, _sig
from . import roles

_SENSE_NAMES = {"SENSE", "OUTS", "VOUT_S", "VOUTS", "VOUT_SENSE"}


@dataclass
class Params:
    mode: str = "fixed"         # "fixed", "adj", "set"
    polarity: int = 1           # +1 positive LDO, -1 negative LDO
    vref: float = 1.2           # V, regulation voltage (Vout for fixed, Vfb for adj)
    iset: float = 100e-6        # A, SET pin current (mode="set")
    ifast: float = 0.0          # A, fast-start-up current on SET pin during startup (0: none)
    ilim: float = 0.5           # A, pass-element current limit
    vdo0: float = 0.05          # V, minimum dropout offset
    rpass: float = 0.5          # Ohm, pass-element dropout resistance
    gm: float = 10e-3           # A/V, error amp transconductance
    ro: float = 1e6             # Ohm, error amp DC output resistance
    ccomp: float = 1e-9         # F, error amp dominant-pole capacitance
    rz: float = 10e3            # Ohm, error amp stabilizing zero resistance
    cp: float = 10e-12          # F, error amp high-frequency pole capacitance
    tss: float = 1e-4           # s, internal soft-start time
    iss: float = 0.0            # A, external SS/BYP pin charge current (0: internal tss)
    ss_max: float = 1.2         # V, SS/BYP pin clamp voltage
    ss_k: float = 1.0           # ref tracking slope on SS/BYP
    ss_off: float = 0.0         # ref tracking offset on SS/BYP
    tdelay: float = 0.0         # s, startup delay
    vuv_r: float = 1.2          # V, |Vin| UVLO rising
    vuv_f: float = 1.0          # V, |Vin| UVLO falling
    ven_r: float = 1.2          # V, |Ven| enable rising
    ven_f: float = 1.0          # V, |Ven| enable falling
    en_pullup: float = 0.0      # V, weak internal pull-up on floating EN/_SHDN pin (0: none)
    pg_lo: float = 0.90         # PG window lower fraction
    pg_hi: float = 1.15         # PG window upper fraction
    pg_vref: float = 0.30       # V, PGFB threshold when PGFB pin is present
    iq: float = 1e-4            # A, quiescent current

    def to_json(self):
        return asdict(self)

    @classmethod
    def from_json(cls, d):
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def _g(x):
    return f"{x:.6g}"


def smin(a, b, eps="1e-3"):
    return f"(0.5*(({a})+({b})-sqrt((({a})-({b}))**2+{eps}**2)))"


def smax(a, b, eps="1e-3"):
    return f"(0.5*(({a})+({b})+sqrt((({a})-({b}))**2+{eps}**2)))"


def split_vout_sense(pins, rmap):
    """Separate power VOUT pins from Kelvin SENSE/OUTS pins so sense isn't shorted to out."""
    names = {o: n.upper().strip() for o, n in pins}
    vout_all = list(rmap.get("vout", []))
    sense_all = list(rmap.get("sense", []))
    power = [o for o in vout_all if names.get(o, "") not in _SENSE_NAMES]
    kelvin = [o for o in vout_all if names.get(o, "") in _SENSE_NAMES]
    if power:
        return power, sense_all + kelvin
    return vout_all, sense_all


def subckt(name: str, pins, params: Params) -> str:
    """ngspice subcircuit `name` whose ports follow the symbol's SpiceOrder (gaps filled)."""
    nports = max(o for o, _ in pins)
    port = {o: f"p{o}" for o in range(1, nports + 1)}
    chans, _ = roles.map_pins(pins)
    rmap = chans.get("", {})
    power_out, sense_pins = split_vout_sense(pins, rmap)

    pol = 1 if params.polarity >= 0 else -1
    pol_s = "+" if pol == 1 else "-"
    lines = [
        f".subckt {name} " + " ".join(port[o] for o in range(1, nports + 1)),
        f"* TuxSpice behavioural clone of {name} (LDO, mode={params.mode}, polarity={pol_s}1)",
    ]

    def node(role):
        if role == "vout":
            return port[power_out[0]] if power_out else None
        if role == "sense":
            return port[sense_pins[0]] if sense_pins else None
        lst = rmap.get(role)
        return port[lst[0]] if lst else None

    # Tie same-role pins (e.g. IN1/IN2, GND1/GND2, OUT1/OUT2), keeping Kelvin sense separate
    for role, lst in rmap.items():
        if role in ("vout", "sense"):
            continue
        for o in lst[1:]:
            lines.append(f"R_tie{o} {port[lst[0]]} {port[o]} 1m")
    for o in power_out[1:]:
        lines.append(f"R_tie{o} {port[power_out[0]]} {port[o]} 1m")

    has_gnd = node("gnd") is not None
    g = node("gnd") or "0"
    vin = node("vin")
    vout = node("vout")
    if vin is None:
        raise ValueError(f"{name}: no VIN pin")
    if vout is None:
        raise ValueError(f"{name}: no VOUT pin")

    for o in range(1, nports + 1):
        if port[o] != g:
            lines.append(f"R_hz{o} {port[o]} {g} 1e9")
    if has_gnd:
        lines.append(f"R_gnd {g} 0 1e6")

    vin_mag = f"V({vin},{g})" if pol == 1 else f"(-V({vin},{g}))"

    # VIN UVLO
    uv_mid = (params.vuv_r + params.vuv_f) / 2
    uv_hys = max((params.vuv_r - params.vuv_f) / 2, 1e-3)
    l, uv = _latch("U", "uv", vin_mag, _g(uv_mid), _g(uv_hys))
    lines += l

    # Quiescent current (only when a GND pin exists; floating LDOs return bias through OUT)
    if has_gnd and params.iq > 0:
        iq_sig = _sig(f"({vin_mag}-0.5)/0.2")
        if pol == 1:
            lines.append(f"B_iq {vin} {g} I={_g(params.iq)}*{iq_sig}")
        else:
            lines.append(f"B_iq {g} {vin} I={_g(params.iq)}*{iq_sig}")

    # Enable / shutdown
    en = node("en")
    if en:
        if params.en_pullup != 0.0:
            if params.en_pullup > 0:
                lines.append(
                    f"B_enpu {g} {en} I=(min({_g(params.en_pullup)},max({vin_mag},0))-V({en},{g}))/1e6"
                )
            else:
                lines.append(
                    f"B_enpu {g} {en} I=(max({_g(params.en_pullup)},-max({vin_mag},0))-V({en},{g}))/1e6"
                )
        # Negative LDOs (LT1964, LT3094) commonly support bidirectional EN/_SHDN (either + or - voltage)
        en_mag = f"V({en},{g})" if pol == 1 else f"sqrt(V({en},{g})**2+1e-6)"
        en_mid = (params.ven_r + params.ven_f) / 2
        en_hys = max((params.ven_r - params.ven_f) / 2, 1e-3)
        l, en_s = _latch("U", "en", en_mag, _g(en_mid), _g(en_hys))
        lines += l
        on_expr = f"(V({en_s})*V({uv}))"
    else:
        on_expr = f"V({uv})"

    if params.tdelay > 0:
        lines += [
            f"B_dl 0 u_dl I=({on_expr}>0.5) ? {_g(1 / params.tdelay)}*{_sig('(1.5-V(u_dl))/0.05')} : -V(u_dl)*1e6",
            "C_dl u_dl 0 1",
            "R_dl u_dl 0 1e12",
        ]
        on_expr = f"({on_expr}*{_sig('(V(u_dl)-1)*20')})"

    lines.append(f"B_on u_on 0 V={on_expr}")
    on = "V(u_on)"

    sense = node("sense")
    fbp = node("fb")
    setp = node("set")
    ssp = node("ss") or node("byp")

    # Reference, soft-start, and error signal
    pgfb = node("pgfb")
    if params.mode == "set" and setp:
        # Source pol*iset (plus optional fast-start-up current) from IN into SET,
        # smoothly clamped below |V(in, set)|
        set_head = _sig(f"({pol}*V({vin},{setp})-0.1)/0.05")
        fb_node = sense or vout
        err = f"({pol}*V({setp},{fb_node}))"
        fb_mag = f"V({fb_node},{g})" if pol == 1 else f"(-V({fb_node},{g}))"
        ref_expr = f"V({setp},{g})" if pol == 1 else f"(-V({setp},{g}))"
        if params.ifast > 0:
            if pgfb:
                pg_s = f"V({pgfb},{g})" if pol == 1 else f"(-V({pgfb},{g}))"
                fast_on = f"(1-{_sig(f'({pg_s}-{_g(params.pg_vref)})/0.01')})"
            else:
                fast_on = f"(1-{_sig(f'({ref_expr}-{_g(0.9 * params.vref)})/0.02')})"
            iset_expr = f"({_g(params.iset)}+{_g(params.ifast)}*{fast_on})"
        else:
            iset_expr = _g(params.iset)
        lines.append(f"B_set {vin} {setp} I={pol}*{iset_expr}*{on}*{set_head}")
    else:
        if ssp and params.iss > 0:
            ss_mag = f"V({ssp},{g})" if pol == 1 else f"(-V({ssp},{g}))"
            lines.append(
                f"B_ss {g} {ssp} I={pol}*({on}*{_g(params.iss)}*{_sig(f'({_g(params.ss_max)}-{ss_mag})/0.02')}"
                f"-(1-{on})*{ss_mag}/100)"
            )
            ref_expr = f"max({smin(_g(params.vref), f'{_g(params.ss_k)}*{ss_mag}-({_g(params.ss_off)})')},0)"
        else:
            top = params.vref * 1.2
            lines += [
                f"B_ssi 0 u_ssi I={on}*{_g(top / max(params.tss, 1e-9))}*{_sig(f'({_g(top)}-V(u_ssi))/0.005')}"
                f"-(1-{on})*V(u_ssi)*1e4",
                "C_ssi u_ssi 0 1",
                "R_ssi u_ssi 0 1e12",
            ]
            ref_expr = f"max({smin(_g(params.vref), 'V(u_ssi)')},0)"
        if params.mode == "adj":
            fb_node = fbp or sense or vout
        else:
            fb_node = sense or vout
        fb_mag = f"V({fb_node},{g})" if pol == 1 else f"(-V({fb_node},{g}))"
        err = f"({ref_expr}-({fb_mag}))"

    # Dominant-pole error amp with LHP stabilizing zero, clamped smoothly to [0, 1]
    lines += [
        f"B_ea 0 u_vctrl I={on}*{_g(params.gm)}*(max({err},0)*{_sig('(1-V(u_vctrl))/0.01')}"
        f"+min({err},0)*{_sig('V(u_vctrl)/0.01')})-(1-{on})*V(u_vctrl)/100",
        f"R_ea u_vctrl 0 {_g(params.ro)}",
        f"R_ez u_vctrl u_ez {_g(params.rz)}",
        f"C_ea u_ez 0 {_g(params.ccomp)}",
        f"C_ep u_vctrl 0 {_g(max(params.cp, 1e-13))}",
    ]

    # Pass element with smooth dropout and current limit
    v_in_out = f"V({vin},{vout})" if pol == 1 else f"(-V({vin},{vout}))"
    v_head = smax(f"({v_in_out})-{_g(params.vdo0)}", "0", "5m")
    i_do = f"({v_head}/{_g(max(params.rpass, 1e-4))})"
    vctrl_c = smin(smax("V(u_vctrl)", "0", "1e-3"), "1", "1e-3")
    i_cmd = f"({on}*max({smin(f'({_g(params.ilim)}*{vctrl_c})', i_do, '1e-3')},0))"
    lines.append(f"B_pass {vin} {vout} I={pol}*{i_cmd}")

    # Power good (open drain)
    pg = node("pg")
    if pg:
        if pgfb:
            pg_sig = f"V({pgfb},{g})" if pol == 1 else f"(-V({pgfb},{g}))"
            good = f"({on}*{_sig(f'({pg_sig}-{_g(params.pg_vref)})/0.005')})"
        elif params.mode == "set" and setp:
            good = f"({on}*{_sig(f'({fb_mag}-{_g(params.pg_lo)}*({ref_expr}))/0.01')})"
        else:
            good = (
                f"({on}*{_sig(f'({fb_mag}-{_g(params.pg_lo * params.vref)})/0.005')}*"
                f"{_sig(f'({_g(params.pg_hi * params.vref)}-{fb_mag})/0.005')})"
            )
        lines.append(f"B_pg {pg} {g} I=V({pg},{g})/200*(1-{good})")

    lines.append(f".ends {name}")
    return "\n".join(lines) + "\n"
