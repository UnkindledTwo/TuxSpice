"""Behavioural template for analog switches and multiplexers (SPST, SPDT, N:1 muxes).

Models each switch channel as a smooth voltage-controlled conductance between its two
signal pins:
    g = gon * ctrl + goff * (1 - ctrl)
where digital control inputs are converted via smooth tanh buffers around `vth`, combined
per-channel according to a compact truth table (`Channel.cond`), and delayed through a
first-order RC stage for `t_on` / `t_off` (supporting break-before-make when `t_off < t_on`).
"""
from dataclasses import asdict, dataclass, field
import re

_EXCLUDE_DESC = re.compile(
    r"(?i)\b(switching regulator|switcher|buck|boost|flyback|forward controller|"
    r"switched[- ]capacitor|charge pump|PMIC|LED matrix|battery switch|"
    r"load switch|PWM controller|gate driver|current[- ]mode|CCFL|TIA)\b"
)
_EXCLUDE_PINS = {
    "SW", "SW1", "SW2", "FB", "FB1", "COMP", "COMP1", "BST",
    "NDRV", "PGND", "LX", "LXA", "VOUT", "CHGIN", "BAT",
}

_VDD_RX = re.compile(r"^(VDD|VCC|V\+|VP|VS\+)$", re.I)
_VSS_RX = re.compile(r"^(VSS|VEE|V-|VN|VS-)$", re.I)
_GND_RX = re.compile(r"^(GND|AGND|DGND)$", re.I)
_VL_RX = re.compile(r"^(VL|VLOGIC)$", re.I)
_CTRL_RX = re.compile(
    r"^(IN\d*|IN\d+/F\d+|SEL\d*|A\d+|A\d+/F\d+|ADD[A-D]|_?EN|EN_?B|EN/_?SD|"
    r"INH|CB|CS|WR|RS|RESET|S_EN|VCCEN)$",
    re.I,
)
_SIGNAL_RX = re.compile(
    r"^(S\d*[AB]?|D\d*[AB]?|COM\d*[AB]?|NO\d*[AB]?|NC\d*[AB]?|RF\d*[AB]?|RFC[AB]?|AB\d+)$",
    re.I,
)


def classify_pins(pins) -> dict[str, list[tuple[int, str]]]:
    """Classify symbol `[(order, name), ...]` into supply, control, signal, and other pins."""
    out: dict[str, list[tuple[int, str]]] = {
        "vdd": [], "vss": [], "gnd": [], "vl": [],
        "ctrl": [], "signal": [], "other": [],
    }
    for order, name in pins:
        n = name.strip()
        if _VDD_RX.fullmatch(n):
            out["vdd"].append((order, name))
        elif _VSS_RX.fullmatch(n):
            out["vss"].append((order, name))
        elif _GND_RX.fullmatch(n):
            out["gnd"].append((order, name))
        elif _VL_RX.fullmatch(n):
            out["vl"].append((order, name))
        elif _CTRL_RX.fullmatch(n):
            out["ctrl"].append((order, name))
        elif _SIGNAL_RX.fullmatch(n):
            out["signal"].append((order, name))
        else:
            out["other"].append((order, name))
    return out


def is_analog_switch(part) -> bool:
    """True if `part` (inventory.Part or dict) is an actual analog switch or multiplexer."""
    desc = part["description"] if isinstance(part, dict) else getattr(part, "description", "")
    pins = part["pins"] if isinstance(part, dict) else getattr(part, "pins", [])
    if _EXCLUDE_DESC.search(desc or ""):
        return False
    if len(pins) < 4:
        return False
    pin_names = {n.upper().strip() for _, n in pins}
    if pin_names & _EXCLUDE_PINS:
        return False
    cls = classify_pins(pins)
    return len(cls["ctrl"]) >= 1 and len(cls["signal"]) >= 2


@dataclass
class Channel:
    """One switch path between signal pins `pin_a` and `pin_b` (by SpiceOrder).

    `cond` maps `{ctrl_pin_order: 0 | 1}`; the channel conducts when every listed
    control pin matches its required logic level.
    """
    pin_a: int
    pin_b: int
    cond: dict[int, int] = field(default_factory=dict)
    ron: float | None = None

    def to_json(self) -> dict:
        d = {
            "pin_a": int(self.pin_a),
            "pin_b": int(self.pin_b),
            "cond": {str(k): int(v) for k, v in sorted(self.cond.items())},
        }
        if self.ron is not None:
            d["ron"] = float(self.ron)
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Channel":
        return cls(
            pin_a=int(d["pin_a"]),
            pin_b=int(d["pin_b"]),
            cond={int(k): int(v) for k, v in d.get("cond", {}).items()},
            ron=float(d["ron"]) if d.get("ron") is not None else None,
        )


@dataclass
class SwitchParams:
    channels: list[Channel] = field(default_factory=list)
    ron: float = 10.0           # Ohm, default on-resistance
    roff: float = 1e9           # Ohm, off-resistance
    vth: float = 1.4            # V, logic input threshold (relative to GND/VSS)
    vwidth: float = 0.05        # V, smooth tanh transition half-width on logic inputs
    t_on: float = 50e-9         # s, turn-on delay (50% to 50%)
    t_off: float = 30e-9        # s, turn-off delay (50% to 50%; t_off < t_on = break-before-make)
    c_on: float = 10e-12        # F, on-state shunt capacitance
    c_off: float = 5e-12        # F, off-state shunt capacitance
    iq: float = 1e-6            # A, quiescent supply current

    def to_json(self) -> dict:
        d = asdict(self)
        d["channels"] = [c.to_json() for c in self.channels]
        return d

    @classmethod
    def from_json(cls, d: dict) -> "SwitchParams":
        kw = {k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k != "channels"}
        chans = [c if isinstance(c, Channel) else Channel.from_json(c)
                 for c in d.get("channels", [])]
        return cls(channels=chans, **kw)


Params = SwitchParams


def _g(x: float) -> str:
    return f"{x:.6g}"


def render_switch(name: str, pins, params: SwitchParams) -> str:
    """Render an ngspice-friendly behavioural subcircuit matching the symbol's SpiceOrder."""
    if not pins:
        raise ValueError(f"{name}: no pins provided")
    nports = max(o for o, _ in pins)
    port = {o: f"p{o}" for o in range(1, nports + 1)}
    cls = classify_pins(pins)

    lines = [
        f".subckt {name} " + " ".join(port[o] for o in range(1, nports + 1)),
        f"* TuxSpice behavioural clone of {name} (analog switch/mux, {len(params.channels)} channels)",
    ]

    # Tie duplicate supply/ground pins together
    for role in ("gnd", "vdd", "vss", "vl"):
        lst = cls[role]
        for o, _ in lst[1:]:
            lines.append(f"R_tie{o} {port[lst[0][0]]} {port[o]} 1m")

    # Logic/shunt reference node: prefer GND, fall back to VSS, then global 0
    if cls["gnd"]:
        g = port[cls["gnd"][0][0]]
    elif cls["vss"]:
        g = port[cls["vss"][0][0]]
    else:
        g = "0"

    signal_orders = {o for o, _ in cls["signal"]}
    for ch in params.channels:
        signal_orders.add(ch.pin_a)
        signal_orders.add(ch.pin_b)

    # High-Z resistors to prevent floating nodes (1e12 on signal pins to preserve roff)
    for o in range(1, nports + 1):
        if port[o] != g:
            rhz = "1e12" if o in signal_orders else "1e9"
            lines.append(f"R_hz{o} {port[o]} {g} {rhz}")
    if g != "0":
        lines.append(f"R_gnd {g} 0 1e6")

    # Quiescent supply current
    if cls["vdd"] and params.iq > 0:
        vdd = port[cls["vdd"][0][0]]
        lines.append(
            f"B_iq {vdd} {g} I={_g(params.iq)}*0.5*(1+tanh((V({vdd},{g})-0.5)/0.2))"
        )

    # Smooth digital input buffers for all referenced control pins
    used_ctrls = sorted({c for ch in params.channels for c in ch.cond})
    vth = float(params.vth)
    vwidth = max(float(params.vwidth), 1e-3)
    for c in used_ctrls:
        lines.append(
            f"B_dig{c} u_d{c} 0 V=0.5*(1+tanh((V({port[c]},{g})-({_g(vth)}))/{_g(vwidth)}))"
        )

    # Switch channels: logic product -> RC delay -> smooth conductance
    goff = 1.0 / max(float(params.roff), 1e3)
    tau_on = max(float(params.t_on), 1e-9) / 0.693147
    tau_off = max(float(params.t_off), 1e-9) / 0.693147
    asymmetric = abs(tau_on - tau_off) > 0.05 * max(tau_on, tau_off)

    pin_degree: dict[int, int] = {}
    for idx, ch in enumerate(params.channels):
        pin_degree[ch.pin_a] = pin_degree.get(ch.pin_a, 0) + 1
        pin_degree[ch.pin_b] = pin_degree.get(ch.pin_b, 0) + 1

        terms = []
        for c, lvl in sorted(ch.cond.items()):
            terms.append(f"V(u_d{c})" if lvl else f"(1-V(u_d{c}))")
        expr = "*".join(terms) if terms else "1"

        if asymmetric:
            c_del = 1e-9
            g_on = c_del / tau_on
            g_off = c_del / tau_off
            diff = f"(({expr})-V(u_c{idx}))"
            rate = f"({_g(g_on)}*0.5*(1+tanh({diff}/0.05))+{_g(g_off)}*0.5*(1-tanh({diff}/0.05)))"
            lines += [
                f"B_del{idx} 0 u_c{idx} I={diff}*{rate}",
                f"C_del{idx} u_c{idx} 0 {_g(c_del)}",
                f"R_del{idx} u_c{idx} 0 1e9",
            ]
        else:
            r_del = 1e3
            c_del = tau_on / r_del
            lines += [
                f"B_cmd{idx} u_cmd{idx} 0 V={expr}",
                f"R_del{idx} u_cmd{idx} u_c{idx} {_g(r_del)}",
                f"C_del{idx} u_c{idx} 0 {_g(c_del)}",
            ]

        ch_ron = float(ch.ron) if ch.ron is not None else float(params.ron)
        gon = 1.0 / max(ch_ron, 1e-3)
        ctrl = f"0.5*(1+tanh((V(u_c{idx})-0.5)/0.03))"
        pa, pb = port[ch.pin_a], port[ch.pin_b]
        lines.append(
            f"B_sw{idx} {pa} {pb} I=V({pa},{pb})*({_g(gon)}*{ctrl}+{_g(goff)})"
        )

    # Shunt capacitances on active signal pins
    c_on = max(float(params.c_on), 0.0)
    c_off = max(float(params.c_off), 0.0)
    if c_on > 0 or c_off > 0:
        for o in sorted(pin_degree):
            c_pin = 0.5 * c_on if pin_degree[o] > 1 and c_on > 0 else (c_off if c_off > 0 else 0.5 * c_on)
            if c_pin > 0:
                lines.append(f"C_sh{o} {port[o]} {g} {_g(c_pin)}")

    lines.append(f".ends {name}")
    return "\n".join(lines) + "\n"


subckt = render_switch
