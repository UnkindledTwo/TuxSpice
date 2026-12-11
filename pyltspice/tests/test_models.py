"""TuxSpice's own model library (pyltspice/data/models): every part is simulated in ngspice and
checked against the datasheet typical values it was fitted to. Parts of one kind share a
netlist, so this is a handful of runs."""
import re

import numpy as np
import pytest

from pyltspice import config
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice


def _cards(ext):
    text = (config.BUNDLED_MODELS / f"tuxspice.{ext}").read_text()
    return {m.group(1): m.group(2) for m in re.finditer(r"(?m)^\.model (\S+) (\S+?)\((.*)\)$", text)}


def _op(tmp_path, body, tag):
    res = Simulator("* models\n" + body + ".op\n.end\n", tmp_path / tag).run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    return lambda name: float(np.real(vs.get(name))[0])


GE = (0.08, 0.45)
# name: (test current, typical hFE[, VBE range]) from the datasheets
BJT = {"BC337": (0.1, 250), "BC327": (0.1, 250), "S8050": (0.1, 200), "S8550": (0.1, 200),
       "PN2222A": (0.15, 200), "2N5551": (0.01, 150), "MPSA42": (0.01, 100), "MPSA92": (0.01, 100),
       "BD139": (0.15, 100), "BD140": (0.15, 100), "TIP31C": (1, 60), "TIP32C": (1, 60),
       "TIP41C": (1, 60), "TIP42C": (1, 60), "MJE3055": (2, 50), "MJE2955": (2, 50),
       # germanium: (test current, hFE, VBE range) -- VBE is a few tenths of a volt
       "AC125": (2e-3, 125, GE), "AC126": (2e-3, 140, GE), "AC127": (0.1, 100, GE), "AC128": (0.3, 100, GE),
       "AC187": (0.3, 150, GE), "AC188": (0.3, 150, GE), "OC44": (1e-3, 100, GE), "OC45": (1e-3, 50, GE),
       "OC71": (1e-3, 47, GE), "OC72": (10e-3, 90, GE), "2N404": (10e-3, 60, GE), "2N1305": (10e-3, 80, GE),
       "2N1308": (10e-3, 80, GE), "AF117": (1e-3, 150, GE), "AF139": (1.5e-3, 50, GE)}
# BC107-109, BC177-179, BC237-239, BC307-309, BC546-560: hFE group at 2 mA, 5 V (plain number = B)
BC_GROUPS = {"": 290, "A": 180, "B": 290, "C": 520}


def _bjt_targets(cards):
    out = dict(BJT)
    for name in cards:
        m = re.fullmatch(r"BC(10[789]|17[789]|23[789]|30[789]|5[45]\d|560)([ABC]?)", name)
        if m:
            out[name] = (2e-3, BC_GROUPS[m.group(2)], (0.55, 0.75))
    return out


def test_bjt_hfe_and_vbe(tmp_path):
    cards = _cards("bjt")
    targets = _bjt_targets(cards)
    assert set(cards) == set(targets)
    assert {"BC238", "BC238B", "BC548C", "BC309", "AC128", "OC71"} <= set(cards)
    lines = ["Vp ref 0 5", "Vn refn 0 -5"]
    for k, (name, (ic, *_)) in enumerate(targets.items()):
        pnp = cards[name] == "PNP"
        # the collector current is forced; feedback on the base holds Vce at +-5 V
        lines += [f"I{k} {'c%d 0' % k if pnp else '0 c%d' % k} {ic}",
                  f"E{k} bb{k} 0 c{k} {'refn' if pnp else 'ref'} 1000",
                  f"Vb{k} bb{k} b{k} 0", f"Q{k} c{k} b{k} 0 {name}"]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice.bjt\n", "bjt")
    for k, (name, (ic, hfe, *vr)) in enumerate(targets.items()):
        ib = abs(v(f"I(Vb{k})"))
        vbe = abs(v(f"V(b{k})"))
        lo, hi = vr[0] if vr else (0.55, 1.1)
        assert 0.6 * hfe < ic / ib < 1.5 * hfe, (name, ic / ib)
        assert lo < vbe < hi, (name, vbe)


# name: (current, expected V across it; negative current = reverse, i.e. Vz)
DIODES = {"1N4001": (1, 0.93), "1N4002": (1, 0.93), "1N4004": (1, 0.93), "1N5408": (3, 0.93),
          "FR107": (1, 1.1), "UF4007": (1, 1.3), "MUR160": (1, 1.05), "1N5822": (3, 0.45),
          "BAT85": (1e-3, 0.32), "1N4728A": (-0.076, -3.3), "1N4732A": (-0.053, -4.7),
          "1N4733A": (-0.049, -5.1), "1N4734A": (-0.045, -5.6), "1N4739A": (-0.028, -9.1),
          "1N4740A": (-0.025, -10), "1N4742A": (-0.021, -12), "1N4744A": (-0.017, -15),
          "1N4746A": (-0.014, -18), "1N5231B": (-0.02, -5.1), "BZX84C5V1": (-0.005, -5.1),
          "BZX84C3V3": (-0.005, -3.3), "LED_RED": (0.02, 2.0), "LED_YELLOW": (0.02, 2.05),
          "LED_GREEN": (0.02, 2.2), "LED_BLUE": (0.02, 3.1), "LED_WHITE": (0.02, 3.1),
          # germanium signal diodes: Vf at 1 mA (a few tenths of a volt; silicon is ~0.6)
          "1N34A": (1e-3, 0.32), "1N60": (1e-3, 0.28), "1N270": (1e-3, 0.25), "OA90": (1e-3, 0.35),
          "OA91": (1e-3, 0.33), "OA95": (1e-3, 0.30), "AA119": (1e-3, 0.30)}


def test_diode_forward_and_zener_voltages(tmp_path):
    assert set(_cards("dio")) == set(DIODES)
    lines = []
    for k, (name, (i, _)) in enumerate(DIODES.items()):
        lines += [f"I{k} 0 a{k} {i}", f"D{k} a{k} 0 {name}"]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice.dio\n", "dio")
    for k, (name, (i, want)) in enumerate(DIODES.items()):
        got = v(f"V(a{k})")
        assert abs(got - want) < (0.03 * abs(want) if i < 0 else 0.06), (name, got, want)


# name: (Vgs for Rds(on), test Id, typical Rds(on), Vth)
MOS = {"2N7000": (10, 0.1, 1.2, 2.1), "BS250": (-10, -0.1, 9, -2.0), "AO3400": (10, 2, 0.019, 1.05),
       "IRF520": (10, 4, 0.20, 3), "IRF540": (10, 10, 0.060, 3), "IRF540N": (10, 10, 0.035, 3),
       "IRF640": (10, 9, 0.15, 3), "IRF740": (10, 5, 0.45, 3), "IRF3205": (10, 50, 0.0065, 3),
       "IRLZ44N": (5, 20, 0.020, 1.5), "IRF9540": (-10, -10, 0.15, -3), "IRF9Z34N": (-10, -10, 0.080, -3)}


def test_mosfet_rdson_and_threshold(tmp_path):
    assert set(_cards("mos")) == set(MOS)
    lines = []
    for k, (name, (vgs, idd, _, vth)) in enumerate(MOS.items()):
        s = -1 if vgs < 0 else 1
        lines += [f"Vg{k} g{k} 0 {vgs}", f"I{k} 0 d{k} {idd}", f"M{k} d{k} g{k} 0 {name}",
                  # gate tied to drain at 250 uA reads Vgs(th)
                  f"It{k} 0 t{k} {s * 250e-6}", f"Mt{k} t{k} t{k} 0 {name}"]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice.mos\n", "mos")
    for k, (name, (vgs, idd, ron, vth)) in enumerate(MOS.items()):
        assert 0.75 * ron < v(f"V(d{k})") / idd < 1.3 * ron, (name, v(f"V(d{k})") / idd)
        assert abs(v(f"V(t{k})") - vth) < 0.4, (name, v(f"V(t{k})"))


JFETS = {"2N5457": (3e-3, -1.8), "2N5458": (6e-3, -3.5), "BF245A": (4e-3, -1.5),
         "MPF102": (8e-3, -4.0), "2N5460": (-3e-3, 2.5)}


def test_jfet_idss_and_pinch_off(tmp_path):
    assert set(_cards("jft")) == set(JFETS)
    lines = []
    for k, (name, (idss, vp)) in enumerate(JFETS.items()):
        s = -1 if idss < 0 else 1
        lines += [f"Vd{k} d{k} 0 {15 * s}", f"J{k} d{k} 0 0 {name}",
                  f"Vo{k} o{k} 0 {15 * s}", f"Vgo{k} go{k} 0 {vp * 0.95}", f"Jo{k} o{k} go{k} 0 {name}"]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice.jft\n", "jft")
    for k, (name, (idss, vp)) in enumerate(JFETS.items()):
        got = -v(f"I(Vd{k})")
        assert abs(got - idss) < 0.1 * abs(idss), (name, got)
        assert abs(v(f"I(Vo{k})")) < 0.02 * abs(idss), name        # off near pinch-off


# name: (GBW, SR in V/us, Vos, high/low headroom, single supply?)
OPAMPS = {"LM741": (1e6, 0.5, 1e-3, 2, 2, False), "UA741": (1e6, 0.5, 1e-3, 2, 2, False),
          "LM358": (1e6, 0.3, 2e-3, 1.5, 0.02, True), "LM324": (1.2e6, 0.5, 2e-3, 1.5, 0.02, True),
          "LMV358": (1e6, 1, 1.7e-3, 0.01, 0.01, True), "TL071": (3e6, 13, 3e-3, 1.5, 1.5, False),
          "TL072": (3e6, 13, 3e-3, 1.5, 1.5, False), "TL074": (3e6, 13, 3e-3, 1.5, 1.5, False),
          "TL081": (3e6, 13, 3e-3, 1.5, 1.5, False), "TL082": (3e6, 13, 3e-3, 1.5, 1.5, False),
          "NE5532": (10e6, 9, 0.5e-3, 1.5, 1.5, False), "LM833": (15e6, 7, 0.3e-3, 1.5, 1.5, False),
          "MCP6002": (1e6, 0.6, 1e-3, 0.025, 0.025, True)}


def _opamp_rails(single):
    return ("vp5", "0", 2.5) if single else ("vp15", "vn15", 0.0)


def _supplies():
    return "Vp5 vp5 0 5\nVp15 vp15 0 15\nVn15 vn15 0 -15\nVm mid 0 2.5\n"


def test_opamp_offset_swing_and_bandwidth(tmp_path):
    names = [ln.split()[1] for ln in (config.BUNDLED_MODELS / "tuxspice_opamps.lib").read_text().splitlines()
             if ln.startswith(".subckt") and "TUX_OPAMP" not in ln]
    assert set(names) == set(OPAMPS)
    dc, ac = [_supplies()], [_supplies()]
    for k, (name, (gbw, sr, vos, hr, lr, single)) in enumerate(OPAMPS.items()):
        vp, vn, ref = _opamp_rails(single)
        r = "mid" if single else "0"
        dc += [f"Xf{k} {r} f{k} {vp} {vn} f{k} {name}",                       # follower: Vos
               f"Vh{k} h{k} 0 {ref + 0.5}", f"Xh{k} h{k} {r} {vp} {vn} oh{k} {name}",   # open loop: swing
               f"Vl{k} l{k} 0 {ref - 0.5}", f"Xl{k} l{k} {r} {vp} {vn} ol{k} {name}"]
        ac += [f"Va{k} a{k} {r} AC 1", f"Xa{k} a{k} n{k} {vp} {vn} o{k} {name}",   # gain of 10
               f"Rf{k} o{k} n{k} 9k", f"Rg{k} n{k} {r} 1k"]
    lib = "\n.lib tuxspice_opamps.lib\n"
    v = _op(tmp_path, "\n".join(dc) + lib, "opdc")
    rails = {False: (15, -15), True: (5, 0)}
    for k, (name, (gbw, sr, vos, hr, lr, single)) in enumerate(OPAMPS.items()):
        hi, lo = rails[single]
        ref = _opamp_rails(single)[2]
        assert abs(v(f"V(f{k})") - ref - vos) < 0.2 * vos + 2e-4, (name, v(f"V(f{k})") - ref)
        assert abs(v(f"V(oh{k})") - (hi - hr)) < 0.15, (name, v(f"V(oh{k})"))
        assert abs(v(f"V(ol{k})") - (lo + lr)) < 0.15, (name, v(f"V(ol{k})"))
    res = Simulator("* ac\n" + "\n".join(ac) + lib + ".ac dec 50 10 100Meg\n.end\n", tmp_path / "opac").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    f = np.real(p.x)
    for k, (name, (gbw, *_)) in enumerate(OPAMPS.items()):
        mag = np.abs(vs.get(f"V(o{k})"))
        f3 = f[np.argmax(mag < mag[0] / np.sqrt(2))]
        assert 0.8 * gbw / 10 < f3 < 1.25 * gbw / 10, (name, f3)


def test_opamp_slew_rate(tmp_path):
    tran = [_supplies()]
    for k, (name, (gbw, sr, vos, hr, lr, single)) in enumerate(OPAMPS.items()):
        vp, vn, ref = _opamp_rails(single)
        step = 1.0 if single else 5.0
        tran += [f"Vs{k} s{k} 0 PULSE({ref - step} {ref + step} 1u 1n 1n 1 2)",
                 f"Xs{k} s{k} o{k} {vp} {vn} o{k} {name}"]
    res = Simulator("* sr\n" + "\n".join(tran) + "\n.lib tuxspice_opamps.lib\n.tran 1n 20u 0 5n\n.end\n",
                    tmp_path / "sr").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    for k, (name, (gbw, sr, vos, hr, lr, single)) in enumerate(OPAMPS.items()):
        ref, step = _opamp_rails(single)[2], (1.0 if single else 5.0)
        after = t > 1e-6
        o = np.real(vs.get(f"V(o{k})"))[after]
        lo, hi = ref - 0.6 * step, ref + 0.6 * step        # 20 % .. 80 % of the step
        t0, t1 = np.interp([lo, hi], o, t[after])           # output rises monotonically
        slope = (hi - lo) / (t1 - t0) / 1e6
        assert 0.8 * sr < slope < 1.2 * sr, (name, slope)


def test_bundled_models_found_by_name_and_symbols_by_library(tmp_path):
    """Placing a part needs no .lib: model cards come in like standard.*, op-amp symbols carry
    their model file, and LTspice's own cards win when both define a name."""
    from pyltspice.model.library import default_library
    from pyltspice.sim import ltcompat
    assert ltcompat.standard_model("BC337").startswith(".model BC337 NPN")
    sym = default_library().get("OpAmps\\LM358")
    assert sym is not None and sym.attrs["ModelFile"] == "tuxspice_opamps.lib"
    nl = "* led\nV1 a 0 5\nR1 a b 150\nD1 b 0 LED_RED\nQ1 c b2 0 BC337\nV2 c 0 1\nV3 b2 0 0.6\n.op\n.end\n"
    res = Simulator(nl, tmp_path / "led").run()
    assert res.ok, res.errors
    v = VectorSet(res.plots[0])
    assert 1.9 < float(np.real(v.get("V(b)"))[0]) < 2.1
    if (config.CMP_DIR / "standard.bjt").exists():
        assert "mfg=NXP" in ltcompat.standard_model("2N3904")       # LTspice's card, not ours
    for f in ltcompat.model_card_files()[4:]:
        assert f.exists(), f


@pytest.mark.parametrize("name", sorted(OPAMPS))
def test_opamp_symbols_match_their_subckt(name):
    from pyltspice.model.asy import load_asy
    sym = load_asy(config.BUNDLED_SYM / "OpAmps" / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name and sym.attrs["Prefix"] == "X"
    assert [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))] == \
        ["In+", "In-", "V+", "V-", "OUT"]


def test_schematic_with_bundled_opamp_simulates(tmp_path):
    """OpAmps\\LM358 from TuxSpice's symbols: the netlist pulls in its model file by itself."""
    from pyltspice.model import asc
    from pyltspice.model.library import default_library
    from pyltspice.model.netlist import generate_netlist
    sch = asc.parse_asc("Version 4\nSHEET 1 880 680\n"
                        "SYMBOL OpAmps\\\\LM358 0 0 R0\nSYMATTR InstName U1\n"
                        "FLAG -32 80 in\nFLAG -32 48 out\nFLAG 32 64 out\nFLAG 0 32 vcc\nFLAG 0 96 0\n"
                        "TEXT 0 200 Left 2 !V1 vcc 0 5\\nV2 in 0 2\n"
                        "TEXT 0 240 Left 2 !.op\n")
    nl = generate_netlist(sch, default_library()).text
    assert "XU1 in out vcc 0 out LM358" in nl and "tuxspice_opamps.lib" in nl
    res = Simulator(nl, tmp_path / "u1").run()
    assert res.ok, res.errors
    assert abs(float(np.real(VectorSet(res.plots[0]).get("V(out)"))[0]) - 2.002) < 1e-3


# germanium leakage, typical at 25 C: transistors Icbo (Vcb = 10 V); diodes (V, I) reverse points
GE_ICBO = {"AC125": 2e-6, "AC126": 2e-6, "AC127": 4e-6, "AC128": 8e-6, "AC187": 8e-6, "AC188": 8e-6,
           "OC44": 2e-6, "OC45": 2e-6, "OC71": 4e-6, "OC72": 6e-6, "2N404": 2e-6, "2N1305": 3e-6,
           "2N1308": 3e-6, "AF117": 1e-6, "AF139": 1e-6}
GE_DIODE_LEAK = {"1N34A": ((1, 3e-6), (50, 170e-6)), "1N60": ((1, 2e-6), (30, 100e-6)),
                 "1N270": ((1, 1e-6), (50, 30e-6)), "OA90": ((1, 3e-6), (20, 60e-6)),
                 "OA91": ((1, 1.5e-6), (50, 40e-6)), "OA95": ((1, 1.5e-6), (50, 40e-6)),
                 "AA119": ((1, 3e-6), (30, 80e-6))}


def test_germanium_leakage(tmp_path):
    """Germanium leaks: Icbo is microamps and roughly doubles every 9-10 C, an open base turns it
    into Iceo ~ hFE x Icbo (what fuzz-pedal biasing fights), and diode leakage grows with
    reverse voltage."""
    cards = _cards("bjt")
    assert {n for n in cards if "germanium" in _card_text("bjt", n)} == set(GE_ICBO)
    lines = []
    for k, name in enumerate(GE_ICBO):
        s = -1 if cards[name] == "PNP" else 1
        lines += [f"Vc{k} c{k} 0 {10 * s}", f"Q{k} c{k} 0 e{k} {name}", f"Re{k} e{k} 0 1G",       # emitter open
                  f"Vo{k} o{k} 0 {6 * s}", f"Qo{k} o{k} b{k} 0 {name}", f"Rb{k} b{k} 0 1G"]       # base open
    for k, (name, pts) in enumerate(GE_DIODE_LEAK.items()):
        lines += [f"Vd{k}_{j} d{k}_{j} 0 {-v}" + f"\nD{k}_{j} d{k}_{j} 0 {name}" for j, (v, _) in enumerate(pts)]
    body = "\n".join(lines) + "\n.lib tuxspice.bjt\n.lib tuxspice.dio\n"
    v25 = _op(tmp_path, body + ".temp 25\n", "ge25")
    v35 = _op(tmp_path, body + ".temp 35\n", "ge35")
    for k, (name, icbo) in enumerate(GE_ICBO.items()):
        got = abs(v25(f"I(Vc{k})"))
        assert 0.7 * icbo < got < 1.4 * icbo, (name, got)
        assert 1.6 < abs(v35(f"I(Vc{k})")) / got < 2.8, (name, abs(v35(f"I(Vc{k})")) / got)
        assert abs(v25(f"I(Vo{k})")) > 20 * got, (name, abs(v25(f"I(Vo{k})")))          # Iceo >> Icbo
    for k, (name, pts) in enumerate(GE_DIODE_LEAK.items()):
        for j, (_, want) in enumerate(pts):
            got = abs(v25(f"I(Vd{k}_{j})"))
            assert 0.6 * want < got < 1.6 * want, (name, pts[j], got)


def _card_text(ext, name):
    return next(l for l in (config.BUNDLED_MODELS / f"tuxspice.{ext}").read_text().splitlines()
                if l.startswith(f".model {name} "))


# ---- 555 timer models & symbols ----

TIMERS = ("NE555", "LM555", "TLC555")


@pytest.mark.parametrize("name", TIMERS)
def test_555_symbols_match_subckt(name):
    from pyltspice.model.asy import load_asy
    sym = load_asy(config.BUNDLED_SYM / "Misc" / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name and sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_555.lib"
    assert [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))] == \
        ["GND", "TRIG", "OUT", "RST", "CV", "THRS", "DIS", "Vcc"]


@pytest.mark.parametrize("part,vcc,voh_min,voh_max", [
    ("NE555", 9.0, 7.2, 8.1),
    ("LM555", 9.0, 7.2, 8.1),
    ("TLC555", 5.0, 4.7, 5.05),
])
def test_555_astable_oscillator(tmp_path, part, vcc, voh_min, voh_max):
    """555 astable: f = 1.44 / ((R1 + 2*R2)*C), duty = (R1 + R2) / (R1 + 2*R2)."""
    r1, r2, c = 10e3, 22e3, 10e-9
    f_want = 1.4427 / ((r1 + 2 * r2) * c)
    duty_want = (r1 + r2) / (r1 + 2 * r2)
    nl = (f"* 555 astable {part}\n"
          f"Vcc vcc 0 {vcc}\n"
          f"R1 vcc dis {r1}\n"
          f"R2 dis cap {r2}\n"
          f"C1 cap 0 {c} IC=0\n"
          f"Ccv cv 0 1n\n"
          f"X1 0 cap out vcc cv cap dis vcc {part}\n"
          f".lib tuxspice_555.lib\n"
          f".tran 1u 3m 0 2u uic\n.end\n")
    res = Simulator(nl, tmp_path / f"ast_{part}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    out = np.real(vs.get("V(out)"))
    cap = np.real(vs.get("V(cap)"))
    # inspect steady-state oscillations after t = 0.5 ms
    mask = t > 0.5e-3
    ts, os_, cs = t[mask], out[mask], cap[mask]
    assert voh_min < float(np.max(os_)) < voh_max
    assert float(np.min(os_)) < 0.3
    # capacitor swings between 1/3 Vcc and 2/3 Vcc
    assert abs(float(np.min(cs)) - vcc / 3) < 0.25
    assert abs(float(np.max(cs)) - 2 * vcc / 3) < 0.25
    mid = 0.5 * (float(np.max(os_)) + float(np.min(os_)))
    high = os_ > mid
    rises = np.where((~high[:-1]) & high[1:])[0]
    falls = np.where(high[:-1] & (~high[1:]))[0]
    assert len(rises) >= 4
    periods = np.diff(ts[rises])
    f_got = 1.0 / float(np.mean(periods))
    assert abs(f_got - f_want) / f_want < 0.05, (part, f_got, f_want)
    # duty cycle from matched rising -> falling intervals
    t_rise = ts[rises[0]]
    f_after = ts[falls[ts[falls] > t_rise]]
    assert len(f_after) >= 1
    duty_got = float(f_after[0] - t_rise) / float(periods[0])
    assert abs(duty_got - duty_want) < 0.05, (part, duty_got, duty_want)


def test_555_monostable_and_reset(tmp_path):
    """NE555 monostable pulse width t_w = ln(3)*R*C = 1.1*R*C, and active-low RST."""
    r, c = 10e3, 10e-9
    tw_want = np.log(3.0) * r * c
    nl = (f"* 555 monostable\n"
          f"Vcc vcc 0 9\n"
          f"Vtrig trig 0 PULSE(9 0 50u 100n 100n 10u 1m)\n"
          f"Vrst rst 0 PULSE(9 0 350u 100n 100n 50u 1m)\n"
          f"R1 vcc cap {r}\n"
          f"C1 cap 0 {c} IC=0\n"
          f"Ccv cv 0 10n\n"
          f"X1 0 trig out rst cv cap cap vcc NE555\n"
          f".lib tuxspice_555.lib\n"
          f".tran 1u 500u 0 1u uic\n.end\n")
    res = Simulator(nl, tmp_path / "mono555").run()
    assert res.ok, res.errors
    p = res.main_plot()
    t = np.real(p.x)
    out = np.real(VectorSet(p).get("V(out)"))
    high = out > 4.0
    rises = np.where((~high[:-1]) & high[1:])[0]
    falls = np.where(high[:-1] & (~high[1:]))[0]
    assert len(rises) >= 1 and len(falls) >= 1
    tw_got = float(t[falls[0]] - t[rises[0]])
    assert abs(tw_got - tw_want) / tw_want < 0.06, (tw_got, tw_want)


def test_schematic_with_bundled_555_simulates(tmp_path):
    """Misc\\LM555 from TuxSpice's symbols auto-includes tuxspice_555.lib and oscillates."""
    from pyltspice.model import asc
    from pyltspice.model.library import default_library
    from pyltspice.model.netlist import generate_netlist
    sch = asc.parse_asc("Version 4\nSHEET 1 880 680\n"
                        "SYMBOL Misc\\\\LM555 0 0 R0\nSYMATTR InstName U1\n"
                        "FLAG -112 -96 0\nFLAG -112 -32 cap\nFLAG -112 32 out\nFLAG -112 96 vcc\n"
                        "FLAG 112 96 cv\nFLAG 112 32 cap\nFLAG 112 -32 dis\nFLAG 112 -96 vcc\n"
                        "TEXT 0 200 Left 2 !Vcc vcc 0 9\\nR1 vcc dis 10k\\nR2 dis cap 22k\\nC1 cap 0 10n IC=0\n"
                        "TEXT 0 240 Left 2 !.tran 2u 2m 0 2u uic\n")
    nl = generate_netlist(sch, default_library()).text
    assert "XU1 0 cap out vcc cv cap dis vcc LM555" in nl and "tuxspice_555.lib" in nl
    res = Simulator(nl, tmp_path / "sch555").run()
    assert res.ok, res.errors
    out = np.real(VectorSet(res.main_plot()).get("V(out)"))
    assert float(np.max(out)) > 7.0 and float(np.min(out)) < 0.3


# ---- CD4000 CMOS logic models & symbols ----

CD4000_PINS = {
    "CD4001B": ["A", "B", "Y", "VDD", "VSS"],
    "CD4011B": ["A", "B", "Y", "VDD", "VSS"],
    "CD4013B": ["D", "CLK", "SET", "RST", "Q", "QN", "VDD", "VSS"],
    "CD4017B": ["CLK", "INH", "RST", "Q0", "Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9", "CO", "VDD", "VSS"],
    "CD4049UB": ["A", "Y", "VDD", "VSS"],
    "CD4066B": ["IN", "OUT", "CTRL", "VDD", "VSS"],
    "CD4069UB": ["A", "Y", "VDD", "VSS"],
    "CD4070B": ["A", "B", "Y", "VDD", "VSS"],
    "CD4071B": ["A", "B", "Y", "VDD", "VSS"],
    "CD4081B": ["A", "B", "Y", "VDD", "VSS"],
    "CD4093B": ["A", "B", "Y", "VDD", "VSS"],
}


@pytest.mark.parametrize("name,pins", sorted(CD4000_PINS.items()))
def test_cd4000_symbols_match_subckt(name, pins):
    from pyltspice.model.asy import load_asy
    sym = load_asy(config.BUNDLED_SYM / "CD4000" / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name and sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_cd4000.lib"
    assert [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))] == pins


@pytest.mark.parametrize("vdd", [5.0, 12.0])
def test_cd4000_combinational_gates_truth_table(tmp_path, vdd):
    """Verify NOR/NAND/XOR/OR/AND/INV truth tables and rail-to-rail swing at 5 V and 12 V."""
    # 4 intervals of 10 us each: (A, B) = (0,0), (0,1), (1,0), (1,1)
    nl = (f"* cd4000 gates {vdd}V\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Va a 0 PWL(0 0 19.9u 0 20u {vdd} 40u {vdd})\n"
          f"Vb b 0 PWL(0 0 9.9u 0 10u {vdd} 19.9u {vdd} 20u 0 29.9u 0 30u {vdd} 40u {vdd})\n"
          f"Xnor a b y_nor vdd 0 CD4001B\n"
          f"Xnand a b y_nand vdd 0 CD4011B\n"
          f"Xxor a b y_xor vdd 0 CD4070B\n"
          f"Xor a b y_or vdd 0 CD4071B\n"
          f"Xand a b y_and vdd 0 CD4081B\n"
          f"Xinv1 a y_inv1 vdd 0 CD4049UB\n"
          f"Xinv2 a y_inv2 vdd 0 CD4069UB\n"
          f".lib tuxspice_cd4000.lib\n"
          f".tran 100n 40u\n.end\n")
    res = Simulator(nl, tmp_path / f"cd_gates_{int(vdd)}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    sample_t = [5e-6, 15e-6, 25e-6, 35e-6]
    expected = {
        "y_nor":  [1, 0, 0, 0],
        "y_nand": [1, 1, 1, 0],
        "y_xor":  [0, 1, 1, 0],
        "y_or":   [0, 1, 1, 1],
        "y_and":  [0, 0, 0, 1],
        "y_inv1": [1, 1, 0, 0],
        "y_inv2": [1, 1, 0, 0],
    }
    for node, bits in expected.items():
        y = np.real(vs.get(f"V({node})"))
        for ts, bit in zip(sample_t, bits):
            val = float(np.interp(ts, t, y))
            want = vdd if bit else 0.0
            assert abs(val - want) < 0.05 * vdd, (node, ts, val, want)


def test_cd4093_schmitt_hysteresis(tmp_path):
    """CD4093B NAND Schmitt trigger shows distinct Vt+ (~0.60*VDD) and Vt- (~0.38*VDD)."""
    vdd = 10.0
    nl = (f"* cd4093 hysteresis\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vin a 0 PWL(0 0 100u {vdd} 200u 0)\n"
          f"X1 a vdd y vdd 0 CD4093B\n"
          f".lib tuxspice_cd4000.lib\n"
          f".tran 100n 200u 0 200n\n.end\n")
    res = Simulator(nl, tmp_path / "cd4093").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    a = np.real(vs.get("V(a)"))
    y = np.real(vs.get("V(y)"))
    # rising sweep (0..100 us): output falls from VDD to 0 at Vt+
    rise_mask = t < 100e-6
    yr = y[rise_mask]
    ar = a[rise_mask]
    idx_fall = int(np.argmax(yr < 0.5 * vdd))
    vtp = float(ar[idx_fall])
    # falling sweep (100..200 us): output rises from 0 to VDD at Vt-
    fall_mask = t >= 100e-6
    yf = y[fall_mask]
    af = a[fall_mask]
    idx_rise = int(np.argmax(yf > 0.5 * vdd))
    vtn = float(af[idx_rise])
    assert 5.5 < vtp < 6.5, vtp
    assert 3.3 < vtn < 4.3, vtn
    assert vtp - vtn > 1.8, (vtp, vtn)


def test_cd4013_dff_toggle_and_async_set_rst(tmp_path):
    """CD4013B wired as T-flip-flop (D=QN) toggles on each rising CLK edge and obeys SET/RST."""
    vdd = 5.0
    nl = (f"* cd4013 toggle\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vclk clk 0 PULSE(0 {vdd} 5u 50n 50n 5u 10u)\n"
          f"Vset set 0 PWL(0 0 42u 0 42.1u {vdd} 45u {vdd} 45.1u 0)\n"
          f"Vrst rst 0 PWL(0 0 52u 0 52.1u {vdd} 55u {vdd} 55.1u 0)\n"
          f"X1 qn clk set rst q qn vdd 0 CD4013B\n"
          f".lib tuxspice_cd4000.lib\n"
          f".tran 50n 60u 0 100n\n.end\n")
    res = Simulator(nl, tmp_path / "cd4013").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    q = np.real(vs.get("V(q)"))
    qn = np.real(vs.get("V(qn)"))
    # Rising clock edges at 5, 15, 25, 35 us -> Q should toggle 0 -> 1 -> 0 -> 1 -> 0
    for ts, want_q in [(2e-6, 0), (8e-6, 1), (18e-6, 0), (28e-6, 1), (38e-6, 0)]:
        qv = float(np.interp(ts, t, q))
        qnv = float(np.interp(ts, t, qn))
        assert abs(qv - want_q * vdd) < 0.3, (ts, qv, want_q)
        assert abs(qnv - (1 - want_q) * vdd) < 0.3, (ts, qnv, want_q)
    # Async SET at 42..45 us forces Q=1; async RST at 52..55 us forces Q=0
    assert float(np.interp(44e-6, t, q)) > 4.7
    assert float(np.interp(54e-6, t, q)) < 0.3


def test_cd4017_decade_counter(tmp_path):
    """CD4017B steps one-hot Q0..Q9 on each rising clock edge, wraps at 10, and toggles CO."""
    vdd = 5.0
    nl = (f"* cd4017 decade counter\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vclk clk 0 PULSE(0 {vdd} 5u 50n 50n 5u 10u)\n"
          f"X1 clk 0 0 q0 q1 q2 q3 q4 q5 q6 q7 q8 q9 co vdd 0 CD4017B\n"
          f".lib tuxspice_cd4000.lib\n"
          f".tran 100n 115u 0 200n\n.end\n")
    res = Simulator(nl, tmp_path / "cd4017").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    qs = [np.real(vs.get(f"V(q{i})")) for i in range(10)]
    co = np.real(vs.get("V(co)"))
    # Sample before first clock (state 0) and after each of the first 11 rising edges
    for step in range(12):
        ts = 2e-6 + step * 10e-6
        active = step % 10
        vals = [float(np.interp(ts, t, q)) for q in qs]
        for idx, val in enumerate(vals):
            want = vdd if idx == active else 0.0
            assert abs(val - want) < 0.3, (step, idx, val, want)
        co_val = float(np.interp(ts, t, co))
        co_want = vdd if active < 5 else 0.0
        assert abs(co_val - co_want) < 0.3, (step, co_val, co_want)


def test_cd4066_analog_switch(tmp_path):
    """CD4066B passes analog signal with low Ron when CTRL=VDD and isolates when CTRL=VSS."""
    vdd = 10.0
    nl = (f"* cd4066 switch\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vin in 0 4.0\n"
          f"Vctrl ctrl 0 PWL(0 {vdd} 10u {vdd} 10.1u 0 20u 0)\n"
          f"X1 in out ctrl vdd 0 CD4066B\n"
          f"Rload out 0 10k\n"
          f".lib tuxspice_cd4000.lib\n"
          f".tran 100n 20u\n.end\n")
    res = Simulator(nl, tmp_path / "cd4066").run()
    assert res.ok, res.errors
    p = res.main_plot()
    t = np.real(p.x)
    out = np.real(VectorSet(p).get("V(out)"))
    v_on = float(np.interp(5e-6, t, out))
    v_off = float(np.interp(15e-6, t, out))
    # At 10 V supply, Ron ~ 133 ohm -> Vout ~ 4.0 * 10k / 10.133k = 3.947 V
    assert 3.85 < v_on < 4.0, v_on
    assert abs(v_off) < 1e-3, v_off


def test_schematic_with_bundled_cd4000_simulates(tmp_path):
    """CD4000\\CD4011B from TuxSpice's symbols auto-includes tuxspice_cd4000.lib."""
    from pyltspice.model import asc
    from pyltspice.model.library import default_library
    from pyltspice.model.netlist import generate_netlist
    sch = asc.parse_asc("Version 4\nSHEET 1 880 680\n"
                        "SYMBOL CD4000\\\\CD4011B 0 0 R0\nSYMATTR InstName U1\n"
                        "FLAG -48 -16 a\nFLAG -48 16 b\nFLAG 48 0 y\nFLAG 0 -48 vdd\nFLAG 0 48 0\n"
                        "TEXT 0 200 Left 2 !Vdd vdd 0 5\\nVa a 0 5\\nVb b 0 5\n"
                        "TEXT 0 240 Left 2 !.op\n")
    nl = generate_netlist(sch, default_library()).text
    assert "XU1 a b y vdd 0 CD4011B" in nl and "tuxspice_cd4000.lib" in nl
    res = Simulator(nl, tmp_path / "sch4011").run()
    assert res.ok, res.errors
    assert float(np.real(VectorSet(res.plots[0]).get("V(y)"))[0]) < 0.1

