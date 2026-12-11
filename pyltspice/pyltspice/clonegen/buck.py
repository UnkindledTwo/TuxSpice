"""Behavioural template for step-down converters with an integrated switch (SW pin).

One peak-current-mode core per channel:
  clock    relaxation ramp r (0..1) at f, fixed or set by the current out of RT (f = rt_k*I^rt_p)
  latch    s (high side on) set by the clock pulse, reset by peak current, max duty or disable;
           a blanking timer gives the minimum on-time
  loop     error amp gm into ITH (the pin, or an internal Rc+Cc||Cp network), peak-current
           command ics*(V(ITH)-vith0) clamped to ilim, slope compensation, burst at light load
  switches high side and synchronous low side as conductances (diode emulation unless FCM)
  aux      soft-start (SS pin current or an internal ramp), EN and VIN UVLO with hysteresis,
           power-good window, INTVCC regulator, quiescent current
Every transition is a tanh step or a first-order state node, as the rest of sim/ does, so
ngspice's time step never collapses on a hard edge. Parameters come from `fit.py`.
"""
from dataclasses import dataclass, asdict, field

from ..sim.adevices import _latch, _sig
from . import roles


@dataclass
class Channel:
    vref: float = 0.8            # V, regulation point of FB
    fb_div: float = 0.0          # fixed-output parts: FB = V(VOUT)*fb_div (0: FB pin)
    fsw: float = 1e6             # Hz without an RT pin
    rt_v: float = 1.0            # V held on RT
    rt_k: float = 0.0            # f = rt_k * I(RT)^rt_p
    rt_p: float = 1.0
    ilim: float = 3.0            # A, peak switch current limit
    ron_hs: float = 0.1
    ron_ls: float = 0.05
    sync: bool = True            # integrated low-side switch
    gm: float = 100e-6           # A/V error amp
    rc: float = 100e3            # internal compensation (no ITH pin)
    cc: float = 50e-12
    cp: float = 1e-12
    ics: float = 4.0             # A per V of ITH above vith0
    vith0: float = 0.4
    vith_max: float = 2.0
    slope: float = 0.5           # A of slope compensation at the end of a cycle
    dmax: float = 0.95
    tblank: float = 60e-9        # minimum on-time
    iss: float = 2e-6            # A into the SS pin
    ss_max: float = 2.0          # V the SS pin rises to
    ss_k: float = 1.0            # FB follows ss_k*V(SS)-ss_off during soft-start
    ss_off: float = 0.0
    tss: float = 1e-3            # s, internal soft-start (no SS pin)
    tdelay: float = 0.0          # s from enable to the start of soft-start
    ven_r: float = 1.05          # V, EN rising/falling thresholds
    ven_f: float = 1.0
    en_pullup: float = 0.0       # V, weak internal pull-up on floating EN/_SHDN pin (0: none)
    pg_lo: float = 0.92          # PG window as a fraction of vref
    pg_hi: float = 1.08
    iburst: float = 0.0          # A, minimum peak current at light load (0: pulse every cycle)
    burst_mode: str = "always"   # when bursting applies: always, never, mode_low, mode_high
    fcm_mode: str = "never"      # when the low side may conduct both ways: never, mode_low, mode_high
    l_int: float = 0.0           # H, internal inductor for uModule parts (0: external L)
    r_fb_top: float = 0.0        # Ohm, internal top feedback resistor VOUT->FB (0: external)


@dataclass
class Params:
    channels: dict = field(default_factory=dict)       # channel id -> Channel
    vuv_r: float = 3.0           # VIN UVLO rising/falling
    vuv_f: float = 2.8
    iq: float = 1e-3
    vintvcc: float = 3.4
    mode_th: float = 1.0         # V on MODE separating low and high

    def to_json(self):
        return asdict(self)

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        d["channels"] = {k: Channel(**v) for k, v in d.get("channels", {}).items()}
        return cls(**d)


def _g(x):
    return f"{x:.6g}"


def smin(a, b, eps="1e-3"):
    return f"(0.5*(({a})+({b})-sqrt((({a})-({b}))**2+{eps}**2)))"


def smax(a, b, eps="1e-3"):
    return f"(0.5*(({a})+({b})+sqrt((({a})-({b}))**2+{eps}**2)))"


def _mode_cond(kind, mode_node, g, th):
    if kind == "always":
        return "1"
    if kind == "never" or mode_node is None:
        return "0" if kind != "always" else "1"
    s = _sig(f"(V({mode_node},{g})-{_g(th)})/0.05")
    return s if kind == "mode_high" else f"(1-{s})"


def subckt(name: str, pins, params: Params) -> str:
    """ngspice subcircuit `name` whose ports follow the symbol's SpiceOrder (gaps filled)."""
    nports = max(o for o, _ in pins)
    port = {o: f"p{o}" for o in range(1, nports + 1)}
    chans, unknown = roles.map_pins(pins)
    shared = chans.get("", {})
    fmax = max((c.fsw for c in params.channels.values() if c.fsw > 0), default=1e6)
    maxstep = min(max(1 / (8 * fmax), 20e-9), 500e-9)
    lines = [f".subckt {name} " + " ".join(port[o] for o in range(1, nports + 1)),
             f"* TuxSpice behavioural clone of {name} (step-down, peak current mode)",
             f"* tuxspice: maxstep={_g(maxstep)}"]

    def node(role, ch=""):
        lst = chans.get(ch, {}).get(role) or (shared.get(role) if ch else None)
        return port[lst[0]] if lst else None

    used = set()
    for ch, rmap in chans.items():          # tie same-role pins (VIN1/VIN2, GND1/GND2)
        for role, lst in rmap.items():
            for o in lst[1:]:
                lines.append(f"R_tie{o} {port[lst[0]]} {port[o]} 1m")
            used |= set(lst)
    g = node("gnd") or "0"
    vin = node("vin")
    if vin is None:
        raise ValueError(f"{name}: no VIN pin")
    for o in range(1, nports + 1):          # every port gets a DC path
        if port[o] != g:
            lines.append(f"R_hz{o} {port[o]} {g} 1e9")
    if g != "0":
        lines.append(f"R_gnd {g} 0 1e6")

    l, uv = _latch("U", "uv", f"V({vin},{g})", _g((params.vuv_r + params.vuv_f) / 2),
                   _g((params.vuv_r - params.vuv_f) / 2))
    lines += l
    lines.append(f"B_iq {vin} {g} I={_g(params.iq)}*{_sig(f'(V({vin},{g})-1)/0.2')}")
    mode = node("mode")
    if mode:
        lines.append(f"R_mode {mode} {g} 1e7")

    rt = node("rt")
    rt_sense = None
    if rt and any(c.rt_k > 0 for c in params.channels.values()):
        lines += [f"V_rt {rt} rt_x 0", f"B_rt rt_x {g} V={_g(next(iter(params.channels.values())).rt_v)}"]
        rt_sense = "abs(I(V_rt))"

    on_any = []
    for ch, c in sorted(params.channels.items()):
        k = f"c{ch or 0}"
        sw, fbp, en, ss, ith, pg, bst = (node(r, ch) for r in ("sw", "fb", "en", "ss", "ith", "pg", "bst"))
        vout = node("vout", ch)
        if sw is None:
            if c.l_int > 0 and vout:
                sw = f"{k}sw"
            else:
                continue
        if c.l_int > 0 and vout:
            lines += [f"L{k}int {sw} {k}lm {_g(c.l_int)}", f"R{k}dcr {k}lm {vout} 10m"]
        if c.r_fb_top > 0 and vout and fbp:
            lines.append(f"R{k}fbt {vout} {fbp} {_g(c.r_fb_top)}")
        # enable
        if en:
            if c.en_pullup > 0:
                lines.append(f"B{k}enpu {g} {en} I=(min({_g(c.en_pullup)},max(V({vin},{g}),0))-V({en},{g}))/1e6")
            l, en_s = _latch(k, "en", f"V({en},{g})", _g((c.ven_r + c.ven_f) / 2), _g((c.ven_r - c.ven_f) / 2))
            lines += l
            on = f"(V({en_s})*V({uv}))"
        else:
            on = f"V({uv})"
        if c.tdelay > 0:            # start-up delay: a timer that runs while enabled
            lines += [f"B{k}dl 0 {k}dl I=({on}>0.5) ? {_g(1 / c.tdelay)}*{_sig(f'(1.5-V({k}dl))/0.05')} : -V({k}dl)*1e6",
                      f"C{k}dl {k}dl 0 1", f"R{k}dl {k}dl 0 1e12"]
            on = f"{on}*{_sig(f'(V({k}dl)-1)*20')}"
        lines.append(f"B{k}on {k}on 0 V={on}")
        on = f"V({k}on)"
        on_any.append(on)
        # soft-start
        if ss and c.iss > 0:
            lines.append(f"B{k}ss {g} {ss} I={on}*{_g(c.iss)}*{_sig(f'({_g(c.ss_max)}-V({ss},{g}))/0.02')}"
                         f"-(1-{on})*V({ss},{g})/100")
            ss_v = f"V({ss},{g})"
            ref = f"max({smin(_g(c.vref), f'{_g(c.ss_k)}*{ss_v}-({_g(c.ss_off)})')},0)"
        else:
            top = c.vref * 1.2
            lines += [f"B{k}ssi 0 {k}ssi I={on}*{_g(top / max(c.tss, 1e-9))}*{_sig(f'({_g(top)}-V({k}ssi))/0.005')}"
                      f"-(1-{on})*V({k}ssi)*1e4",
                      f"C{k}ssi {k}ssi 0 1", f"R{k}ssi {k}ssi 0 1e12"]
            ss_v = f"V({k}ssi)"
            ref = f"max({smin(_g(c.vref), ss_v)},0)"
        fb = f"V({vout},{g})*{_g(c.fb_div)}" if (c.fb_div and vout) else f"V({fbp},{g})" if fbp else "0"
        # error amp and compensation
        if ith:
            ithn = ith
        else:
            ithn = f"{k}ith"
            lines += [f"R{k}rc {ithn} {k}cc {_g(c.rc)}", f"C{k}cc {k}cc {g} {_g(c.cc)}"]
        lines.append(f"C{k}cp {ithn} {g} {_g(max(c.cp, 1e-13))}")
        lines.append(f"B{k}ea {g} {ithn} I={on}*{_g(c.gm)}*(max({ref}-{fb},0)*"
                     f"{_sig(f'({_g(c.vith_max)}-V({ithn},{g}))/0.02')}+min({ref}-{fb},0)*"
                     f"{_sig(f'V({ithn},{g})/0.02')})-(1-{on})*V({ithn},{g})/1e3")
        # peak current command with burst floor
        dem = f"({_g(c.ics)}*(V({ithn},{g})-{_g(c.vith0)}))"
        ipk = smin(dem, _g(c.ilim), "0.01")
        burst = _mode_cond(c.burst_mode, mode, g, params.mode_th) if c.iburst > 0 else "0"
        if burst != "0":
            lines.append(f"B{k}bm {k}bm 0 V={burst}")
            bm = f"V({k}bm)"
            ib = _g(c.iburst)
            ipk = f"({bm}*{smax(ipk, ib, '0.01')}+(1-{bm})*{ipk})"
            skip = f"(1-{bm}*(1-{_sig(f'({dem}-0.5*{ib})/(0.05*{ib})')}))"
        else:          # pulse skipping: no cycle starts while the loop asks for no current
            skip = _sig(f"{dem}/{_g(max(0.02 * c.ilim, 1e-3))}")
        # clock
        f = (f"min(max({_g(c.rt_k)}*{rt_sense}**{_g(c.rt_p)},{_g(c.fsw / 20)}),{_g(c.fsw * 5)})"
             if rt_sense and c.rt_k > 0 else _g(c.fsw))
        lines.append(f"B{k}f {k}f 0 V=({f})*1e-6")     # f in MHz
        fhz = f"(V({k}f)*1e6)"
        # clock: an XSPICE oscillator, whose digital edges are simulator breakpoints, so no
        # cycle is stepped over; the analog ramp r restarts on each clock pulse
        lines += [f"A{k}osc {k}f {k}ckd {k}oscm",
                  f".model {k}oscm d_osc(cntl_array=[0 1000] freq_array=[0 1e9] duty_cycle=0.03 "
                  f"init_phase=0 rise_delay=1e-10 fall_delay=1e-10)",
                  f"A{k}ckb [{k}ckd] [{k}ck] {k}ckbm",
                  f".model {k}ckbm dac_bridge(out_low=0 out_high=1 t_rise=1e-9 t_fall=1e-9)"]
        ck = f"V({k}ck)"
        lines += [f"B{k}r 0 {k}r I=time>0 ? {fhz}*(1-{ck})-{ck}*V({k}r)*{fhz}*200 : -V({k}r)",
                  f"C{k}r {k}r 0 1", f"R{k}r {k}r 0 1e9"]
        # leading-edge blanking (minimum on-time) from the cycle's ramp, not from the latch,
        # so a reset can't stall half way
        blank = _sig(f"(V({k}r)-{fhz}*{_g(c.tblank)}-0.03)*100")
        ghs = 1 / max(c.ron_hs, 1e-4)
        # break-before-make: the low side is off before the high side starts to conduct
        hs_on = _sig(f"(V({k}s)-0.8)*40")
        ls_on = f"(1-{_sig(f'(V({k}s)-0.2)*40')})"
        ihs = f"(V({vin},{sw})*{_g(ghs)}*{hs_on})"
        oc = _sig(f"({ihs}-{ipk}+{_g(c.slope)}*V({k}r))/{_g(max(0.01 * c.ilim, 1e-3))}")
        maxd = _sig(f"(V({k}r)-{_g(c.dmax)})*100")
        rst = f"max(max({oc}*{blank}*(1-{ck}),{maxd}),1-{on})"
        setx = f"({ck}*{skip}*{on})"
        tau = 1 / (c.fsw * 1000)
        hold = _sig(f"(V({k}s)-0.5)*20")         # bistable: a half-reset latch finishes falling
        lines += [f"B{k}s 0 {k}s I=((1-{rst})*max({setx},{hold})-V({k}s))*1e-3",
                  f"C{k}s {k}s 0 {_g(tau * 1e-3)}", f"R{k}s {k}s 0 1e12"]
        # switches
        lines.append(f"B{k}hs {vin} {sw} I=V({vin},{sw})*({_g(ghs)}*{hs_on}+1e-9)")
        if c.sync:
            fcm = _mode_cond(c.fcm_mode, mode, g, params.mode_th)
            # diode emulation: a per-cycle latch z, armed while the high side is on and cleared
            # when the low-side current reverses (SW above 10 mV while the low side conducts).
            # A conductance gated by V(SW) itself would have a negative-resistance region.
            rev = _sig(f"(V({sw},{g})-0.01)/0.002")
            zt = f"max({hs_on},{_sig(f'(V({k}z)-0.5)*20')}*(1-{rev}*{ls_on}))"
            lines += [f"B{k}z 0 {k}z I=({zt}-V({k}z))*1e-3",
                      f"C{k}z {k}z 0 {_g(tau * 1e-3)}", f"R{k}z {k}z 0 1e12"]
            de = _sig(f"(V({k}z)-0.5)*20")
            cond = de if fcm == "0" else f"({fcm}+(1-{fcm})*{de})"
            lines.append(f"B{k}ls {sw} {g} I=V({sw},{g})*{_g(1 / max(c.ron_ls, 1e-4))}*{ls_on}*{on}*{cond}")
            lines.append(f"D{k}body {g} {sw} {k}dbody")
        lines += [f"D{k}hb {sw} {vin} {k}dbody", f".model {k}dbody D(Is=1e-9 N=1.5 Rs=10m)"]
        # power good (open drain), boost cap pin
        if pg:
            good = (f"({on}*{_sig(f'({fb}-{_g(c.pg_lo * c.vref)})/0.005')}*"
                    f"{_sig(f'({_g(c.pg_hi * c.vref)}-{fb})/0.005')})")
            lines.append(f"B{k}pg {pg} {g} I=V({pg},{g})/200*(1-{good})")
        if bst:
            lines.append(f"R{k}bst {bst} {sw} 1e7")
            if node("intvcc"):          # internal boost diode from INTVCC
                lines.append(f"D{k}bst {node('intvcc')} {bst} {k}dbody")
    icc = node("intvcc")
    if icc:
        on = on_any[0] if on_any else "1"
        for o in on_any[1:]:
            on = f"max({on},{o})"
        lines.append(f"B_icc {g} {icc} I=(min({_g(params.vintvcc)},max(V({vin},{g})-0.3,0))*({on})"
                     f"-V({icc},{g}))/2")
    lines.append(f".ends {name}")
    return "\n".join(lines) + "\n"
