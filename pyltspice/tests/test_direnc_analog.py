"""Verification suite for Direnc.net linear regulators, op-amps, instrumentation amps,
open-collector comparators, and LM35 temperature sensor in ngspice."""
import numpy as np
import pytest

from pyltspice import config
from pyltspice.model import asc
from pyltspice.model.asy import load_asy
from pyltspice.model.library import default_library
from pyltspice.model.netlist import generate_netlist
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice


def _op(tmp_path, body, tag):
    res = Simulator("* direnc analog\n" + body + ".op\n.end\n", tmp_path / tag).run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    return lambda name: float(np.real(vs.get(name))[0])


# ---- 1. Symbol & library metadata verification ----

REGULATOR_SYMS = {
    "LM7805": ["IN", "GND", "OUT"],
    "L7805": ["IN", "GND", "OUT"],
    "78L05": ["IN", "GND", "OUT"],
    "78M05": ["IN", "GND", "OUT"],
    "LM7812": ["IN", "GND", "OUT"],
    "7812": ["IN", "GND", "OUT"],
    "LM78L15": ["IN", "GND", "OUT"],
    "78L15": ["IN", "GND", "OUT"],
    "LM7905": ["IN", "GND", "OUT"],
    "L7905": ["IN", "GND", "OUT"],
    "79L05": ["IN", "GND", "OUT"],
    "LM7906": ["IN", "GND", "OUT"],
    "L7906": ["IN", "GND", "OUT"],
    "LM7908": ["IN", "GND", "OUT"],
    "L7908": ["IN", "GND", "OUT"],
    "LM7909": ["IN", "GND", "OUT"],
    "L7909": ["IN", "GND", "OUT"],
    "LM317": ["IN", "ADJ", "OUT"],
    "AMS1117-5.0": ["IN", "GND", "OUT"],
    "AMS1117_5V": ["IN", "GND", "OUT"],
    "AMS1117-3.3": ["IN", "GND", "OUT"],
    "AMS1117_3V3": ["IN", "GND", "OUT"],
}

ANALOG_SYMS = {
    ("OpAmps", "CA3130"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "CA3140"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "CA3240"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "LM224"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "LM258"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "AD620"): ["IN-", "IN+", "RG1", "RG2", "V+", "V-", "OUT", "REF"],
    ("OpAmps", "AD623"): ["IN-", "IN+", "RG1", "RG2", "V+", "V-", "OUT", "REF"],
    ("Comparators", "LM239"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Comparators", "LM293"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Comparators", "LM311"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Sensors", "LM35"): ["VCC", "OUT", "GND"],
}


@pytest.mark.parametrize("name,pins", sorted(REGULATOR_SYMS.items()))
def test_regulator_symbols_match_subckt(name, pins):
    sym = load_asy(config.BUNDLED_SYM / "Regulators" / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name and sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_regulators.lib"
    assert [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))] == pins
    assert default_library().get(f"Regulators\\{name}") is not None


@pytest.mark.parametrize("folder,name,pins", [(f, n, p) for (f, n), p in sorted(ANALOG_SYMS.items())])
def test_analog_ic_symbols_match_subckt(folder, name, pins):
    sym = load_asy(config.BUNDLED_SYM / folder / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name and sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_analog_ics.lib"
    assert [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))] == pins
    assert default_library().get(f"{folder}\\{name}") is not None


# ---- 2. Linear Voltage Regulators ----

# name: (Vnom, Vdo, Ilim, Vin_reg)
POS_REGS = {
    "LM7805": (5.0, 2.0, 1.5, 10.0),
    "L7805": (5.0, 2.0, 1.5, 10.0),
    "78L05": (5.0, 1.7, 0.15, 10.0),
    "78M05": (5.0, 2.0, 0.7, 10.0),
    "LM7812": (12.0, 2.0, 1.5, 16.0),
    "7812": (12.0, 2.0, 1.5, 16.0),
    "LM78L15": (15.0, 1.7, 0.15, 19.0),
    "78L15": (15.0, 1.7, 0.15, 19.0),
    "AMS1117-5.0": (5.0, 1.1, 1.0, 6.5),
    "AMS1117_5V": (5.0, 1.1, 1.0, 6.5),
    "AMS1117-3.3": (3.3, 1.1, 1.0, 4.8),
    "AMS1117_3V3": (3.3, 1.1, 1.0, 4.8),
}


def test_positive_and_ldo_regulators(tmp_path):
    lines = []
    for k, (name, (vnom, vdo, ilim, vin_reg)) in enumerate(POS_REGS.items()):
        rload = vnom / (0.2 * ilim)
        vin_drop = vnom + 0.3 * vdo
        lines += [
            # Normal regulation
            f"Vr{k} vr{k} 0 {vin_reg}",
            f"Xr{k} vr{k} 0 or{k} {name}",
            f"Rr{k} or{k} 0 {rload}",
            # Dropout region
            f"Vd{k} vd{k} 0 {vin_drop}",
            f"Xd{k} vd{k} 0 od{k} {name}",
            f"Rd{k} od{k} 0 {rload}",
            # Current limit (shorted through 0.1 ohm sense resistor)
            f"Vs{k} vs{k} 0 {vin_reg}",
            f"Xs{k} vs{k} 0 os{k} {name}",
            f"Rs{k} os{k} 0 0.1",
        ]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice_regulators.lib\n", "pos_regs")
    for k, (name, (vnom, vdo, ilim, _)) in enumerate(POS_REGS.items()):
        v_reg = v(f"V(or{k})")
        assert abs(v_reg - vnom) < 0.05, (name, v_reg, vnom)
        v_drop = v(f"V(od{k})")
        expected_drop = (vnom + 0.3 * vdo) - vdo
        assert abs(v_drop - expected_drop) < 0.15, (name, v_drop, expected_drop)
        i_short = v(f"V(os{k})") / 0.1
        assert 0.9 * ilim < i_short < 1.1 * ilim, (name, i_short, ilim)


NEG_REGS = {
    "LM7905": (-5.0, 2.0, 1.5, -10.0),
    "L7905": (-5.0, 2.0, 1.5, -10.0),
    "79L05": (-5.0, 1.7, 0.15, -10.0),
    "LM7906": (-6.0, 2.0, 1.5, -11.0),
    "L7906": (-6.0, 2.0, 1.5, -11.0),
    "LM7908": (-8.0, 2.0, 1.5, -13.0),
    "L7908": (-8.0, 2.0, 1.5, -13.0),
    "LM7909": (-9.0, 2.0, 1.5, -14.0),
    "L7909": (-9.0, 2.0, 1.5, -14.0),
}


def test_negative_regulators(tmp_path):
    lines = []
    for k, (name, (vnom, vdo, ilim, vin_reg)) in enumerate(NEG_REGS.items()):
        rload = abs(vnom) / (0.2 * ilim)
        vin_drop = vnom - 0.3 * vdo
        lines += [
            f"Vr{k} vr{k} 0 {vin_reg}",
            f"Xr{k} vr{k} 0 or{k} {name}",
            f"Rr{k} or{k} 0 {rload}",
            f"Vd{k} vd{k} 0 {vin_drop}",
            f"Xd{k} vd{k} 0 od{k} {name}",
            f"Rd{k} od{k} 0 {rload}",
            f"Vs{k} vs{k} 0 {vin_reg}",
            f"Xs{k} vs{k} 0 os{k} {name}",
            f"Rs{k} os{k} 0 0.1",
        ]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice_regulators.lib\n", "neg_regs")
    for k, (name, (vnom, vdo, ilim, _)) in enumerate(NEG_REGS.items()):
        v_reg = v(f"V(or{k})")
        assert abs(v_reg - vnom) < 0.05, (name, v_reg, vnom)
        v_drop = v(f"V(od{k})")
        expected_drop = (vnom - 0.3 * vdo) + vdo
        assert abs(v_drop - expected_drop) < 0.15, (name, v_drop, expected_drop)
        i_short = abs(v(f"V(os{k})")) / 0.1
        assert 0.9 * ilim < i_short < 1.1 * ilim, (name, i_short, ilim)


def test_lm317_adjustable_regulation_and_iadj(tmp_path):
    """LM317 regulates V(OUT, ADJ) = 1.25 V with ~50 uA Iadj."""
    # Case 1: R1=240, R2=720 -> Vout = 1.25*(1 + 720/240) + 50u*720 = 5.036 V
    # Case 2: R1=240, R2=1.92k -> Vout = 1.25*(1 + 8) + 50u*1920 = 11.346 V
    # Case 3: Dropout (Vin=5 V, set for 5 V -> drops to ~3 V)
    body = """
Vin1 in1 0 12
X1 in1 adj1 out1 LM317
R1a out1 adj1 240
R2a adj1 0 720
Rl1 out1 0 100

Vin2 in2 0 18
X2 in2 adj2 out2 LM317
R1b out2 adj2 240
R2b adj2 0 1920
Rl2 out2 0 100

Vin3 in3 0 5
X3 in3 adj3 out3 LM317
R1c out3 adj3 240
R2c adj3 0 720
Rl3 out3 0 100
.lib tuxspice_regulators.lib
"""
    v = _op(tmp_path, body, "lm317")
    v_ref1 = v("V(out1)") - v("V(adj1)")
    assert abs(v_ref1 - 1.25) < 0.01, v_ref1
    # Check Vout includes Iadj*R2 contribution (~5.036 V)
    assert abs(v("V(out1)") - 5.036) < 0.015, v("V(out1)")
    # Measure Iadj directly from KCL at adj1: I(R2a) - I(R1a)
    iadj = v("V(adj1)") / 720.0 - (v("V(out1)") - v("V(adj1)")) / 240.0
    assert 45e-6 < iadj < 55e-6, iadj
    assert abs(v("V(out2)") - 11.346) < 0.025, v("V(out2)")
    # Dropout: Vin=5 V, Vdo~2 V -> Vout ~ 3 V
    assert 2.7 < v("V(out3)") < 3.3, v("V(out3)")


# ---- 3. Op-Amps ----

# name: (GBW, SR V/us, Vos, Vohr, Volr, single_supply)
NEW_OPAMPS = {
    "CA3130": (4e6, 10.0, 8e-3, 0.05, 0.05, True),
    "CA3140": (4.5e6, 9.0, 5e-3, 2.0, 0.1, False),
    "CA3240": (4.5e6, 9.0, 5e-3, 2.0, 0.1, False),
    "LM224": (1.2e6, 0.5, 2e-3, 1.5, 0.02, True),
    "LM258": (1.0e6, 0.3, 2e-3, 1.5, 0.02, True),
}


def test_new_opamps_follower_gain_swing_and_gbw(tmp_path):
    supplies = "Vp5 vp5 0 5\nVp15 vp15 0 15\nVn15 vn15 0 -15\nVm mid 0 2.5\n"
    dc, ac = [supplies], [supplies]
    for k, (name, (gbw, sr, vos, hr, lr, single)) in enumerate(NEW_OPAMPS.items()):
        vp, vn, ref = ("vp5", "0", 2.5) if single else ("vp15", "vn15", 0.0)
        r = "mid" if single else "0"
        dc += [
            # Unity-gain follower
            f"Xf{k} {r} f{k} {vp} {vn} f{k} {name}",
            # Non-inverting gain of 5 (Vin = ref + 0.2 V -> Vout = ref + 1.0 V)
            f"Vg{k} g{k} 0 {ref + 0.2}",
            f"Xg{k} g{k} gn{k} {vp} {vn} go{k} {name}",
            f"Rfg{k} go{k} gn{k} 4k",
            f"Rgg{k} gn{k} {r} 1k",
            # Open-loop swing limits
            f"Vh{k} h{k} 0 {ref + 0.5}",
            f"Xh{k} h{k} {r} {vp} {vn} oh{k} {name}",
            f"Vl{k} l{k} 0 {ref - 0.5}",
            f"Xl{k} l{k} {r} {vp} {vn} ol{k} {name}",
        ]
        ac += [
            f"Va{k} a{k} {r} AC 1",
            f"Xa{k} a{k} n{k} {vp} {vn} o{k} {name}",
            f"Rf{k} o{k} n{k} 9k",
            f"Rg{k} n{k} {r} 1k",
        ]
    lib = "\n.lib tuxspice_analog_ics.lib\n"
    v = _op(tmp_path, "\n".join(dc) + lib, "new_op_dc")
    for k, (name, (gbw, sr, vos, hr, lr, single)) in enumerate(NEW_OPAMPS.items()):
        hi, lo, ref = (5.0, 0.0, 2.5) if single else (15.0, -15.0, 0.0)
        assert abs(v(f"V(f{k})") - ref - vos) < 0.2 * vos + 2e-4, (name, v(f"V(f{k})") - ref)
        # Non-inverting gain of 5: Vout ~ ref + 5*(0.2 + Vos)
        assert abs(v(f"V(go{k})") - (ref + 5 * (0.2 + vos))) < 0.02, (name, v(f"V(go{k})"))
        assert abs(v(f"V(oh{k})") - (hi - hr)) < 0.15, (name, v(f"V(oh{k})"))
        assert abs(v(f"V(ol{k})") - (lo + lr)) < 0.15, (name, v(f"V(ol{k})"))
    res = Simulator("* ac\n" + "\n".join(ac) + lib + ".ac dec 50 10 100Meg\n.end\n", tmp_path / "new_op_ac").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    f = np.real(p.x)
    for k, (name, (gbw, *_)) in enumerate(NEW_OPAMPS.items()):
        mag = np.abs(vs.get(f"V(o{k})"))
        f3 = f[np.argmax(mag < mag[0] / np.sqrt(2))]
        assert 0.8 * gbw / 10 < f3 < 1.25 * gbw / 10, (name, f3)


# ---- 4. Instrumentation Amplifiers (AD620, AD623) ----

def test_ad620_and_ad623_gain_ref_and_cmrr(tmp_path):
    """AD620 (G = 1 + 49.4k/Rg) and AD623 (G = 1 + 100k/Rg) with open Rg, external Rg, and REF."""
    body = """
Vp15 vp15 0 15
Vn15 vn15 0 -15
Vp5 vp5 0 5

* AD620 G=1 (no Rg), Vin_diff = 0.5 V, Vcm = 2.0 V, REF = 0
Vcm1 cm1 0 2.0
Vd1 ip1 cm1 0.5
X620_1 cm1 ip1 rg1a rg2a vp15 vn15 o620_1 0 AD620

* AD620 G=11 (Rg = 4.94k), Vin_diff = 0.2 V, REF = 1.0 V -> Vout = 1.0 + 2.2 = 3.2 V
Vd2 ip2 cm1 0.2
Vref2 ref2 0 1.0
X620_11 cm1 ip2 rg1b rg2b vp15 vn15 o620_11 ref2 AD620
Rg620_11 rg1b rg2b 4.94k

* AD620 G=100 (Rg = 499), Vin_diff = 0.05 V, REF = 0 -> Vout = 5.0 V
Vd3 ip3 0 0.05
X620_100 0 ip3 rg1c rg2c vp15 vn15 o620_100 0 AD620
Rg620_100 rg1c rg2c 499

* AD623 single-supply 5 V, G=1 (no Rg), Vcm = 1.5 V, Vin_diff = 0.4 V, REF = 1.0 V -> 1.4 V
Vcm4 cm4 0 1.5
Vd4 ip4 cm4 0.4
Vref4 ref4 0 1.0
X623_1 cm4 ip4 rg1d rg2d vp5 0 o623_1 ref4 AD623

* AD623 single-supply 5 V, G=11 (Rg = 10k), Vin_diff = 0.2 V, REF = 1.0 V -> 1.0 + 2.2 = 3.2 V
Vd5 ip5 cm4 0.2
X623_11 cm4 ip5 rg1e rg2e vp5 0 o623_11 ref4 AD623
Rg623_11 rg1e rg2e 10k

* AD623 G=101 (Rg = 1k), Vin_diff = 0.02 V, REF = 1.0 V -> 1.0 + 2.02 = 3.02 V
Vd6 ip6 cm4 0.02
X623_101 cm4 ip6 rg1f rg2f vp5 0 o623_101 ref4 AD623
Rg623_101 rg1f rg2f 1k
.lib tuxspice_analog_ics.lib
"""
    v = _op(tmp_path, body, "ina")
    assert abs(v("V(o620_1)") - 0.5) < 0.005, v("V(o620_1)")
    assert abs(v("V(o620_11)") - 3.2) < 0.01, v("V(o620_11)")
    assert abs(v("V(o620_100)") - 5.0) < 0.05, v("V(o620_100)")
    assert abs(v("V(o623_1)") - 1.4) < 0.005, v("V(o623_1)")
    assert abs(v("V(o623_11)") - 3.2) < 0.01, v("V(o623_11)")
    assert abs(v("V(o623_101)") - 3.02) < 0.03, v("V(o623_101)")


# ---- 5. Open-Collector Comparators (LM239, LM293, LM311) ----

COMPARATORS = ("LM239", "LM293", "LM311")


def test_open_collector_comparators_dc(tmp_path):
    """Verify open-collector pull-down when In+ < In- and Hi-Z pull-up to arbitrary rail when In+ > In-."""
    lines = [
        "Vcc vcc 0 5",
        "Vpu vpu 0 12",
        "Vref ref 0 2.5",
        "Vhi hi 0 3.5",
        "Vlo lo 0 1.5",
    ]
    for k, name in enumerate(COMPARATORS):
        lines += [
            # In+ > In- -> Hi-Z -> pulled up to 12 V through 10k
            f"Xh{k} hi ref vcc 0 oh{k} {name}",
            f"Rh{k} vpu oh{k} 10k",
            # In+ < In- -> pulls low near 0 V
            f"Xl{k} lo ref vcc 0 ol{k} {name}",
            f"Rl{k} vcc ol{k} 10k",
        ]
    v = _op(tmp_path, "\n".join(lines) + "\n.lib tuxspice_analog_ics.lib\n", "comp_dc")
    for k, name in enumerate(COMPARATORS):
        assert v(f"V(oh{k})") > 11.95, (name, v(f"V(oh{k})"))
        assert v(f"V(ol{k})") < 0.1, (name, v(f"V(ol{k})"))


def test_comparator_transient_switching(tmp_path):
    """LM311 switches cleanly between 0 V and pull-up rail as triangle wave crosses threshold."""
    nl = """* lm311 tran
Vcc vcc 0 5
Vref ref 0 2.5
Vin in 0 PWL(0 0 10u 5 20u 0)
X1 in ref vcc 0 out LM311
Rpu vcc out 1k
.lib tuxspice_analog_ics.lib
.tran 50n 20u
.end
"""
    res = Simulator(nl, tmp_path / "lm311_tr").run()
    assert res.ok, res.errors
    p = res.main_plot()
    t = np.real(p.x)
    out = np.real(VectorSet(p).get("V(out)"))
    # At t=2u (Vin=1V < 2.5V): low; at t=10u (Vin=5V > 2.5V): high; at t=18u (Vin=1V): low
    assert float(np.interp(2e-6, t, out)) < 0.2
    assert float(np.interp(10e-6, t, out)) > 4.9
    assert float(np.interp(18e-6, t, out)) < 0.2


# ---- 6. Temperature Sensor (LM35) ----

@pytest.mark.parametrize("temp_c,want_v", [
    (None, 0.270),   # ngspice default temperature = 27 C -> 270 mV
    (0, 0.000),
    (25, 0.250),
    (50, 0.500),
    (100, 1.000),
])
def test_lm35_temperature_sensor(tmp_path, temp_c, want_v):
    temp_card = f".temp {temp_c}\n" if temp_c is not None else ""
    body = f"Vcc vcc 0 5\nX1 vcc out 0 LM35\nRload out 0 100k\n{temp_card}.lib tuxspice_analog_ics.lib\n"
    v = _op(tmp_path, body, f"lm35_{temp_c}")
    assert abs(v("V(out)") - want_v) < 1e-3, (temp_c, v("V(out)"), want_v)


# ---- 7. End-to-end schematic auto-include & multi-library coexistence ----

def test_schematics_auto_include_and_coexist(tmp_path):
    """Bundled symbols from Regulators/, OpAmps/, Comparators/, Sensors/ auto-include their libs
    and coexist cleanly with tuxspice_opamps.lib in the same netlist."""
    sch = asc.parse_asc(
        "Version 4\nSHEET 1 880 680\n"
        "SYMBOL Regulators\\\\LM7805 0 0 R0\nSYMATTR InstName U1\n"
        "FLAG -64 0 vin\nFLAG 0 32 0\nFLAG 64 0 v5\n"
        "SYMBOL Sensors\\\\LM35 200 0 R0\nSYMATTR InstName U2\n"
        "FLAG 200 -48 v5\nFLAG 248 0 vtemp\nFLAG 200 48 0\n"
        "SYMBOL OpAmps\\\\CA3140 400 0 R0\nSYMATTR InstName U3\n"
        "FLAG 368 80 vtemp\nFLAG 368 48 vbuf\nFLAG 432 64 vbuf\nFLAG 400 32 v5\nFLAG 400 96 0\n"
        "SYMBOL OpAmps\\\\LM358 600 0 R0\nSYMATTR InstName U4\n"
        "FLAG 568 80 vbuf\nFLAG 568 48 vbuf2\nFLAG 632 64 vbuf2\nFLAG 600 32 v5\nFLAG 600 96 0\n"
        "SYMBOL Comparators\\\\LM311 800 0 R0\nSYMATTR InstName U5\n"
        "FLAG 768 80 vbuf2\nFLAG 768 48 vth\nFLAG 832 64 vcmp\nFLAG 800 32 v5\nFLAG 800 96 0\n"
        "TEXT 0 200 Left 2 !Vin vin 0 9\\nVth vth 0 0.2\\nRpu v5 vcmp 10k\n"
        "TEXT 0 240 Left 2 !.op\n"
    )
    nl = generate_netlist(sch, default_library()).text
    assert "tuxspice_regulators.lib" in nl
    assert "tuxspice_analog_ics.lib" in nl
    assert "tuxspice_opamps.lib" in nl
    res = Simulator(nl, tmp_path / "coexist").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    v5 = float(np.real(vs.get("V(v5)"))[0])
    vtemp = float(np.real(vs.get("V(vtemp)"))[0])
    vcmp = float(np.real(vs.get("V(vcmp)"))[0])
    assert abs(v5 - 5.0) < 0.05, v5
    assert abs(vtemp - 0.270) < 0.002, vtemp
    # vbuf2 (~0.277 V) > vth (0.2 V) -> comparator output Hi-Z -> pulled up to v5 (~5 V)
    assert vcmp > 4.9, vcmp
