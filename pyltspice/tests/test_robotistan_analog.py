"""Verification suite for Robotistan Analog, Power, Regulator, PWM, Supervisor,
Display, Audio Equalizer, and Sensor IC models in ngspice."""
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

LIB = "tuxspice_robotistan_analog.lib"


def _run(tmp_path, body, tag):
    net = f"* robotistan analog\n.lib {LIB}\n" + body + "\n.end\n"
    res = Simulator(net, tmp_path / tag).run()
    assert res.ok, res.errors
    return VectorSet(res.plots[0])


def _op(tmp_path, body, tag):
    vs = _run(tmp_path, body + "\n.op", tag)
    return lambda name: float(np.real(vs.get(name))[0])


# ---- 1. Symbol, library, and netlist verification ----

ALL_SYMS = {
    ("OpAmps", "LM4558"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "LM2902"): ["In+", "In-", "V+", "V-", "OUT"],
    ("OpAmps", "LM348"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Comparators", "LM393"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Comparators", "LM2903"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Comparators", "LM339"): ["In+", "In-", "V+", "V-", "OUT"],
    ("Regulators", "LF33"): ["IN", "GND", "OUT"],
    ("Regulators", "LM723"): ["VZ", "VREF", "INV", "NI", "VCC", "VC", "VOUT", "CS", "CL", "VEE", "COMP"],
    ("Regulators", "MT3608"): ["SW", "GND", "FB", "EN", "IN"],
    ("Regulators", "LM2575-5.0"): ["VIN", "OUT", "GND", "FB", "ON_OFF"],
    ("Regulators", "LM2575-ADJ"): ["VIN", "OUT", "GND", "FB", "ON_OFF"],
    ("Regulators", "LM2576-5.0"): ["VIN", "OUT", "GND", "FB", "ON_OFF"],
    ("Regulators", "LM2576-ADJ"): ["VIN", "OUT", "GND", "FB", "ON_OFF"],
    ("PWM", "SG3525"): [
        "INV", "NI", "SYNC", "OSC", "CT", "RT", "DISCH", "SS",
        "COMP", "SD", "OUTA", "GND", "VC", "OUTB", "VIN", "VREF",
    ],
    ("PWM", "UC2842"): ["COMP", "VFB", "ISENSE", "RTCT", "GND", "OUT", "VCC", "VREF"],
    ("PWM", "TL3845"): ["COMP", "VFB", "ISENSE", "RTCT", "GND", "OUT", "VCC", "VREF"],
    ("Misc", "MAX705"): ["MR", "VCC", "GND", "PFI", "PFO", "WDI", "RESET_B", "WDO"],
    ("Misc", "MAX706"): ["MR", "VCC", "GND", "PFI", "PFO", "WDI", "RESET_B", "WDO"],
    ("Misc", "MAX813"): ["MR", "VCC", "GND", "PFI", "PFO", "WDI", "RESET", "WDO"],
    ("Misc", "LM3914"): [
        "VCC", "GND", "SIG", "RLO", "RHI", "REFOUT", "MODE",
        "LED1", "LED2", "LED3", "LED4", "LED5", "LED6", "LED7", "LED8", "LED9", "LED10",
    ],
    ("Audio", "MSGEQ7"): ["VDD", "VSS", "OUT", "STROBE", "IN", "GND_REF", "RESET", "CKIN"],
    ("Sensors", "A3144"): ["VCC", "GND", "OUT", "B_MT"],
    ("Sensors", "DS18B20"): ["VDD", "DQ", "GND", "TEMP_C"],
}


@pytest.mark.parametrize("folder,name,pins", [(f, n, p) for (f, n), p in sorted(ALL_SYMS.items())])
def test_symbols_load_and_netlist(folder, name, pins):
    sym_path = config.BUNDLED_SYM / folder / f"{name}.asy"
    sym = load_asy(sym_path)
    assert sym.attrs["Prefix"] == "X"
    assert sym.attrs["SpiceModel"] == name
    assert sym.attrs["ModelFile"] == LIB
    ordered = [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))]
    assert ordered == pins
    assert default_library().get(f"{folder}\\{name}") is not None

    # Verify schematic netlisting produces an X-instance with the right model & .lib
    sch = asc.Schematic()
    sch.items.append(asc.SymbolInst(
        symbol=f"{folder}\\{name}",
        x=0, y=0, orient="R0",
        attrs={"InstName": "U1", "Value": name},
    ))
    sch.items.append(asc.Text(0, -200, "Left", 2, "!.op"))
    net = generate_netlist(sch, default_library()).text
    assert f"XU1 " in net
    assert name in net
    assert LIB in net


# ---- 2. Op-Amps: LM4558, LM2902, LM348 ----

OPAMP_SPECS = {
    # name: (GBW_Hz, SR_V_per_s, Vos_V, Volr_V)
    "LM4558": (3e6, 1.0e6, 0.5e-3, 1.5),
    "LM2902": (1.2e6, 0.5e6, 2.0e-3, 0.02),
    "LM348":  (1.0e6, 0.5e6, 1.0e-3, 2.0),
}


def test_opamps_dc_ac_slew(tmp_path):
    # DC follower offset & single-supply low swing for LM2902
    lines = ["Vp vp 0 15", "Vn vn 0 -15"]
    for k, (name, (_, _, vos, _)) in enumerate(OPAMP_SPECS.items()):
        lines += [
            f"X{k} 0 o{k} vp vn o{k} {name}",
            f"R{k} o{k} 0 10k",
        ]
    # LM2902 single-supply near-0V swing check
    lines += [
        "Vs5 vs5 0 5",
        "Xss 0 oss vs5 0 oss LM2902",
        "Rss oss 0 10k",
    ]
    g = _op(tmp_path, "\n".join(lines), "opamp_dc")
    for k, (name, (_, _, vos, _)) in enumerate(OPAMP_SPECS.items()):
        assert g(f"V(o{k})") == pytest.approx(vos, abs=0.5e-3), name
    assert abs(g("V(oss)")) < 0.05  # LM2902 swings down near V-

    # AC GBW (unity-gain inverting / open-loop gain at 10 kHz -> GBW = |Av|*10k)
    ac_lines = ["Vp vp 0 15", "Vn vn 0 -15", "Vin in 0 AC 1"]
    for k, (name, _) in enumerate(OPAMP_SPECS.items()):
        ac_lines += [
            f"X{k} in fb{k} vp vn o{k} {name}",
            f"Rf{k} o{k} fb{k} 1Meg",
            f"Cf{k} fb{k} 0 1",
        ]
    vs_ac = _run(tmp_path, "\n".join(ac_lines) + "\n.ac dec 20 1k 10Meg", "opamp_ac")
    freq = np.real(vs_ac.x)
    for k, (name, (gbw, _, _, _)) in enumerate(OPAMP_SPECS.items()):
        mag = np.abs(vs_ac.get(f"V(o{k})"))
        idx = int(np.argmin(np.abs(mag - 1.0)))
        assert freq[idx] == pytest.approx(gbw, rel=0.15), name

    # Transient slew rate
    tr_lines = ["Vp vp 0 15", "Vn vn 0 -15", "Vin in 0 PULSE(-5 5 1u 10n 10n 50u 100u)"]
    for k, (name, _) in enumerate(OPAMP_SPECS.items()):
        tr_lines += [f"X{k} in o{k} vp vn o{k} {name}", f"R{k} o{k} 0 10k"]
    vs_tr = _run(tmp_path, "\n".join(tr_lines) + "\n.tran 0.2u 40u", "opamp_sr")
    t = np.real(vs_tr.x)
    for k, (name, (_, sr, _, _)) in enumerate(OPAMP_SPECS.items()):
        vo = np.real(vs_tr.get(f"V(o{k})"))
        # Measure dv/dt between -2 V and +2 V
        i1 = int(np.argmax(vo > -2.0))
        i2 = int(np.argmax(vo > 2.0))
        meas_sr = (vo[i2] - vo[i1]) / (t[i2] - t[i1])
        assert meas_sr == pytest.approx(sr, rel=0.2), name


# ---- 3. Open-Collector Comparators: LM393, LM2903, LM339 ----

@pytest.mark.parametrize("name", ["LM393", "LM2903", "LM339"])
def test_comparators_open_collector(tmp_path, name):
    body = f"""
Vcc vcc 0 5
Vref ref 0 2.5
* Case 1: In+ (1.0V) < In- (2.5V) -> OUT pulled LOW (~0.1-0.2V)
Vlo ilo 0 1.0
X1 ilo ref vcc 0 olo {name}
Rpu1 vcc olo 1k
* Case 2: In+ (4.0V) > In- (2.5V) -> OUT Hi-Z (pulled HIGH to 5V)
Vhi ihi 0 4.0
X2 ihi ref vcc 0 ohi {name}
Rpu2 vcc ohi 1k
"""
    g = _op(tmp_path, body, f"cmp_{name}")
    assert g("V(olo)") < 0.3
    assert g("V(ohi)") > 4.95


# ---- 4. LF33 LDO & LM723 Precision Regulator ----

def test_lf33_ldo(tmp_path):
    body = """
* Normal regulation: Vin=5V -> Vout=3.3V at 100mA
V1 in1 0 5.0
X1 in1 0 o1 LF33
R1 o1 0 33
* Dropout: Vin=3.5V (Vdo=0.45V) -> Vout ~ 3.05V
V2 in2 0 3.5
X2 in2 0 o2 LF33
R2 o2 0 33
* Current limit: shorted through 0.2 ohm -> Ilim ~ 0.5A
V3 in3 0 5.0
X3 in3 0 o3 LF33
R3 o3 0 0.2
"""
    g = _op(tmp_path, body, "lf33")
    assert g("V(o1)") == pytest.approx(3.3, abs=0.05)
    assert 2.9 < g("V(o2)") < 3.15
    isc = g("V(o3)") / 0.2
    assert isc == pytest.approx(0.5, rel=0.15)


def test_lm723_regulator(tmp_path):
    body = """
* High-voltage config: VREF (7.15V) -> NI, Vout = 7.15 * (1 + 6.8k/10k) ~ 12.01V
Vcc1 vcc1 0 18
X1 vz1 vref1 inv1 vref1 vcc1 vcc1 out1 out1 out1 0 comp1 LM723
R1a out1 inv1 6.8k
R1b inv1 0 10k
Rl1 out1 0 240
Rz1 vz1 0 1k

* Low-voltage config: VREF divided by 10k/10k -> NI = 3.575V, Vout = INV = 3.575V
Vcc2 vcc2 0 12
X2 vz2 vref2 out2 ni2 vcc2 vcc2 out2 out2 out2 0 comp2 LM723
R2a vref2 ni2 10k
R2b ni2 0 10k
Rl2 out2 0 100

* Current limit test: Rsc=6.5 ohm between CL (out3) and CS (load3) -> Ilim ~ 0.65/6.5 = 100mA
Vcc3 vcc3 0 18
X3 vz3 vref3 inv3 vref3 vcc3 vcc3 out3 load3 out3 0 comp3 LM723
Rsc out3 load3 6.5
R3a load3 inv3 6.8k
R3b inv3 0 10k
Rl3 load3 0 10
"""
    g = _op(tmp_path, body, "lm723")
    assert g("V(vref1)") == pytest.approx(7.15, abs=0.1)
    assert g("V(out1)") == pytest.approx(12.01, rel=0.03)
    assert g("V(out1)") - g("V(vz1)") == pytest.approx(6.2, abs=0.25)
    assert g("V(out2)") == pytest.approx(3.575, rel=0.03)
    ilim = g("V(load3)") / 10.0
    assert 0.07 < ilim < 0.14


# ---- 5. MT3608 Boost Converter ----

def test_mt3608_boost_regulation_and_enable(tmp_path):
    # Target Vout = 0.6 * (1 + 19k/1k) = 12.0 V from Vin = 5.0 V
    body = """
Vin in 0 5.0
L1 in sw 22u
D1 sw out DBOOT
Cout out 0 4.7u IC=5.0
Rload out 0 240
R1 out fb 19k
R2 fb 0 1k
X1 sw 0 fb in in MT3608
.model DBOOT D(Is=1e-8 N=1.05 Rs=0.05)
.tran 0.2u 1.2m uic
"""
    vs = _run(tmp_path, body, "mt3608_boost")
    t = np.real(vs.x)
    vout = np.real(vs.get("V(out)"))
    vfb = np.real(vs.get("V(fb)"))
    tail = t > 0.9e-3
    assert np.mean(vout[tail]) == pytest.approx(12.0, rel=0.08)
    assert np.mean(vfb[tail]) == pytest.approx(0.6, rel=0.08)

    # Disabled (EN = 0) should not boost
    body_dis = """
Vin in 0 5.0
L1 in sw 22u
D1 sw out DBOOT
Cout out 0 4.7u IC=4.6
Rload out 0 240
R1 out fb 19k
R2 fb 0 1k
X1 sw 0 fb 0 in MT3608
.model DBOOT D(Is=1e-8 N=1.05 Rs=0.05)
.tran 1u 200u uic
"""
    vs_dis = _run(tmp_path, body_dis, "mt3608_dis")
    vout_dis = np.real(vs_dis.get("V(out)"))
    assert vout_dis[-1] < 5.0


# ---- 6. LM2575 / LM2576 Simple Switcher Buck Regulators ----

@pytest.mark.parametrize("name,r1,r2,vtarget", [
    ("LM2575-5.0", 0, 0, 5.0),
    ("LM2575-ADJ", 16800, 10000, 3.3),
    ("LM2576-5.0", 0, 0, 5.0),
    ("LM2576-ADJ", 16800, 10000, 3.3),
])
def test_lm257x_buck_regulation(tmp_path, name, r1, r2, vtarget):
    fb_net = "out" if r1 == 0 else "fb"
    div = "" if r1 == 0 else f"R1 out fb {r1}\nR2 fb 0 {r2}\n"
    body = f"""
Vin in 0 12.0
X1 in sw 0 {fb_net} 0 {name}
Dfw 0 sw DFW
L1 sw out 220u
Cout out 0 47u IC={vtarget * 0.8}
Rload out 0 25
{div}
.model DFW D(Is=1e-7 N=1.05 Rs=0.05)
.tran 2u 3m uic
"""
    vs = _run(tmp_path, body, f"buck_{name}")
    t = np.real(vs.x)
    vout = np.real(vs.get("V(out)"))
    tail = t > 2.2e-3
    assert np.mean(vout[tail]) == pytest.approx(vtarget, rel=0.08), name


def test_lm2575_on_off_shutdown(tmp_path):
    body = """
Vin in 0 12.0
Voff off 0 5.0
X1 in sw 0 out off LM2575-5.0
Dfw 0 sw DFW
L1 sw out 220u
Cout out 0 47u IC=0
Rload out 0 25
.model DFW D(Is=1e-7 N=1.05 Rs=0.05)
.tran 5u 500u uic
"""
    vs = _run(tmp_path, body, "lm2575_off")
    vout = np.real(vs.get("V(out)"))
    assert np.max(vout) < 0.2


# ---- 7. PWM Controllers: SG3525, UC2842, TL3845 ----

def test_sg3525_vref_pushpull_and_shutdown(tmp_path):
    # Push-pull operation: NI=2.5V, INV=0V (comp high -> full duty up to deadtime), SD=0
    body = """
Vin vin 0 15.0
Vni ni 0 2.5
Rt rt 0 10k
Ct ct 0 1n
Rd ct disch 100
Css ss 0 10n IC=4.0
X1 0 ni sync osc ct rt disch ss comp 0 outa 0 vin outb vin vref SG3525
Ra outa 0 1k
Rb outb 0 1k
.tran 0.5u 150u uic
"""
    vs = _run(tmp_path, body, "sg3525_run")
    t = np.real(vs.x)
    vref = np.real(vs.get("V(vref)"))
    va = np.real(vs.get("V(outa)"))
    vb = np.real(vs.get("V(outb)"))
    tail = t > 40e-6
    assert np.mean(vref[tail]) == pytest.approx(5.1, abs=0.1)
    assert np.max(va[tail]) > 10.0 and np.min(va[tail]) < 0.5
    assert np.max(vb[tail]) > 10.0 and np.min(vb[tail]) < 0.5
    # Dead-time / push-pull non-overlap: OUTA and OUTB are never simultaneously > 5 V
    assert not np.any((va[tail] > 5.0) & (vb[tail] > 5.0))

    # Shutdown (SD = 5 V) forces both OUTA and OUTB LOW
    body_sd = body.replace("comp 0 outa", "comp sd outa") + "\nVsd sd 0 5.0\n"
    vs_sd = _run(tmp_path, body_sd, "sg3525_sd")
    t_sd = np.real(vs_sd.x)
    tail_sd = t_sd > 20e-6
    assert np.max(np.real(vs_sd.get("V(outa)"))[tail_sd]) < 0.5
    assert np.max(np.real(vs_sd.get("V(outb)"))[tail_sd]) < 0.5


def test_uc2842_and_tl3845(tmp_path):
    # UC2842: UVLO 16V/10V, ~100% max duty
    body_2842 = """
Vcc vcc 0 18.0
Rt vref rtct 10k
Ct rtct 0 1n
X1 comp 0 0 rtct 0 out vcc vref UC2842
Rl out 0 1k
.tran 0.5u 150u uic
"""
    vs1 = _run(tmp_path, body_2842, "uc2842_run")
    t1 = np.real(vs1.x)
    tail1 = t1 > 40e-6
    assert np.mean(np.real(vs1.get("V(vref)"))[tail1]) == pytest.approx(5.0, abs=0.1)
    out1 = np.real(vs1.get("V(out)"))[tail1]
    duty1 = np.mean(out1 > 5.0)
    assert duty1 > 0.65

    # UC2842 below UVLO (12 V starting from 0 -> stays OFF since Vuv_on=16 V)
    g_off = _op(tmp_path, "Vcc vcc 0 12\nX1 comp 0 0 rtct 0 out vcc vref UC2842\nRl out 0 1k", "uc2842_uvlo")
    assert g_off("V(vref)") < 0.2

    # TL3845: UVLO 8.4V/7.6V, 50% max duty
    body_3845 = """
Vcc vcc 0 12.0
Rt vref rtct 10k
Ct rtct 0 1n
X1 comp 0 0 rtct 0 out vcc vref TL3845
Rl out 0 1k
.tran 0.5u 150u uic
"""
    vs2 = _run(tmp_path, body_3845, "tl3845_run")
    t2 = np.real(vs2.x)
    tail2 = t2 > 40e-6
    assert np.mean(np.real(vs2.get("V(vref)"))[tail2]) == pytest.approx(5.0, abs=0.1)
    out2 = np.real(vs2.get("V(out)"))[tail2]
    duty2 = np.mean(out2 > 4.0)
    assert 0.25 < duty2 <= 0.52


# ---- 8. Supervisors: MAX705, MAX706, MAX813 ----

@pytest.mark.parametrize("name,vth,active_high", [
    ("MAX705", 4.65, False),
    ("MAX706", 4.40, False),
    ("MAX813", 4.65, True),
])
def test_supervisors_thresholds_mr_and_pfi(tmp_path, name, vth, active_high):
    body = f"""
* Normal supply (5.0V > Vth), PFI=2.0V (>1.25V), MR open
V1 v1 0 5.0
Vpfi1 pfi1 0 2.0
X1 mr1 v1 0 pfi1 pfo1 0 rst1 wdo1 {name}

* Under-voltage supply (Vth - 0.3V), PFI=0.8V (<1.25V)
V2 v2 0 {vth - 0.3:.2f}
Vpfi2 pfi2 0 0.8
X2 mr2 v2 0 pfi2 pfo2 0 rst2 wdo2 {name}

* Manual reset asserted (MR = 0V) at VCC=5.0V
V3 v3 0 5.0
X3 0 v3 0 pfi1 pfo3 0 rst3 wdo3 {name}
"""
    g = _op(tmp_path, body, f"sup_{name}")
    if active_high:
        assert g("V(rst1)") < 0.2
        assert g("V(rst2)") > (vth - 0.3) - 0.3
        assert g("V(rst3)") > 4.7
    else:
        assert g("V(rst1)") > 4.7
        assert g("V(rst2)") < 0.2
        assert g("V(rst3)") < 0.2
    # Power-fail comparator at 1.25 V
    assert g("V(pfo1)") > 4.7
    assert g("V(pfo2)") < 0.2


# ---- 9. LM3914 Bar/Dot Display Driver ----

def test_lm3914_bar_and_dot_modes(tmp_path):
    # RHI = 5.0V, RLO = 0V -> thresholds at 0.5, 1.0, ..., 5.0 V
    # SIG = 2.75 V -> LEDs 1..5 above threshold, LEDs 6..10 below
    pullups_bar = "\n".join(f"Rb{k} vcc lb{k} 220" for k in range(1, 11))
    pullups_dot = "\n".join(f"Rd{k} vcc ld{k} 220" for k in range(1, 11))
    lb = " ".join(f"lb{k}" for k in range(1, 11))
    ld = " ".join(f"ld{k}" for k in range(1, 11))
    body = f"""
Vcc vcc 0 5.0
Vsig sig 0 2.75
* Bar mode: MODE tied to VCC
Xbar vcc 0 sig 0 vcc refb vcc {lb} LM3914
{pullups_bar}
* Dot mode: MODE tied to GND
Xdot vcc 0 sig 0 vcc refd 0 {ld} LM3914
{pullups_dot}
"""
    g = _op(tmp_path, body, "lm3914")
    assert g("V(refb)") == pytest.approx(1.25, abs=0.05)
    # Bar mode: LEDs 1..5 sink ~10mA (2.2V drop across 220 ohm -> V < 3.5V); LEDs 6..10 OFF (>4.9V)
    for k in range(1, 6):
        assert g(f"V(lb{k})") < 3.5, f"bar LED{k} should be ON"
    for k in range(6, 11):
        assert g(f"V(lb{k})") > 4.9, f"bar LED{k} should be OFF"
    # Dot mode: ONLY LED5 is ON!
    for k in range(1, 11):
        if k == 5:
            assert g(f"V(ld{k})") < 3.5, "dot LED5 should be ON"
        else:
            assert g(f"V(ld{k})") > 4.9, f"dot LED{k} should be OFF"


# ---- 10. MSGEQ7 7-Band Graphic Equalizer ----

def test_msgeq7_band_selectivity_and_strobe(tmp_path):
    # Feed 1 kHz sine (Band 3) centered on GND_REF (via 1uF AC coupling cap),
    # pulse RESET at t=4.0 ms, then step STROBE every 200 us to read bands 0..6.
    body = """
Vdd vdd 0 5.0
Vaud aud 0 SIN(0 0.25 1000)
Cin aud in 1u
Vrst rst 0 PULSE(0 5 4.0m 1u 1u 50u 100m)
Vstb stb 0 PULSE(5 0 4.15m 1u 1u 100u 200u)
X1 vdd 0 out stb in gref rst 0 MSGEQ7
.tran 10u 5.8m
"""
    vs = _run(tmp_path, body, "msgeq7")
    t = np.real(vs.x)
    vout = np.real(vs.get("V(out)"))
    vgref = np.real(vs.get("V(gref)"))
    assert vgref[-1] == pytest.approx(2.5, abs=0.05)

    # Sample each band shortly after each STROBE falling edge:
    # Band 0: 4.10ms (after RESET, before 1st strobe falling edge at 4.15ms)
    # Band 1: 4.20ms, Band 2: 4.40ms, Band 3 (1 kHz): 4.60ms,
    # Band 4: 4.80ms, Band 5: 5.00ms, Band 6: 5.20ms
    sample_times = [4.10e-3, 4.20e-3, 4.40e-3, 4.60e-3, 4.80e-3, 5.00e-3, 5.20e-3]
    bands = [float(np.interp(ts, t, vout)) for ts in sample_times]
    # Band 3 (1 kHz) must be the peak band and well above distant bands 0 (63 Hz) and 6 (16 kHz)
    assert bands[3] > 1.0
    assert bands[3] > 3.0 * bands[0]
    assert bands[3] > 3.0 * bands[6]
    assert int(np.argmax(bands)) == 3


# ---- 11. A3144 Hall-Effect Sensor ----

def test_a3144_hall_hysteresis(tmp_path):
    # Ramp B_MT: 0 -> 15 mT (0..1ms), hold 15mT, ramp down to 8.5 mT (2..3ms, stays LOW!),
    # then ramp down to 0 mT (3..4ms, releases HIGH below 7 mT)
    body = """
Vcc vcc 0 5.0
Rpu vcc out 1k
Vb bmt 0 PWL(0 0  1m 15  2m 15  3m 8.5  3.5m 8.5  4.5m 0)
X1 vcc 0 out bmt A3144
.tran 10u 4.5m
"""
    vs = _run(tmp_path, body, "a3144")
    t = np.real(vs.x)
    vout = np.real(vs.get("V(out)"))
    # At t=0.2ms (B=3 mT): OFF -> OUT HIGH (~5V)
    assert float(np.interp(0.2e-3, t, vout)) > 4.8
    # At t=1.5ms (B=15 mT > 10 mT): ON -> OUT LOW (<0.3V)
    assert float(np.interp(1.5e-3, t, vout)) < 0.3
    # At t=3.25ms (B=8.5 mT, inside 7..10 mT hysteresis window after operating): stays LOW!
    assert float(np.interp(3.25e-3, t, vout)) < 0.3
    # At t=4.4ms (B~1.5 mT < 7 mT): released -> OUT HIGH (~5V)
    assert float(np.interp(4.4e-3, t, vout)) > 4.8


# ---- 12. DS18B20 1-Wire Temperature Sensor ----

def test_ds18b20_presence_pulse_and_temp_dependence(tmp_path):
    def run_at_temp(temp_c: float, tag: str):
        # Master pulls DQ LOW via open-drain switch from t=100u to t=600u (500 us reset pulse),
        # then releases DQ to 4.7k pull-up to 5V.
        body = f"""
Vdd vdd 0 5.0
Rpu vdd dq 4.7k
Vtemp tempc 0 {temp_c}
Vdrv drv 0 PULSE(0 5 100u 1u 1u 500u 5m)
Bmst dq 0 I=0.5*(1+tanh((V(drv)-2.5)/0.2))*20m*tanh(0.5*(V(dq)+sqrt(V(dq)**2+1e-6))/0.1)
X1 vdd dq 0 tempc DS18B20
.tran 2u 1.2m
"""
        vs = _run(tmp_path, body, tag)
        t = np.real(vs.x)
        vdq = np.real(vs.get("V(dq)"))
        idd = -np.real(vs.get("I(Vdd)"))
        # Measure presence pulse width after master releases at t=600u (window 610u..1000u)
        win = (t > 610e-6) & (t < 1000e-6)
        low_mask = vdq[win] < 1.5
        t_win = t[win]
        assert np.any(low_mask), f"No presence pulse detected at {temp_c} C"
        pres_width = float(t_win[low_mask][-1] - t_win[low_mask][0])
        # Bus returns HIGH after presence pulse (at t=1.1m)
        assert float(np.interp(1.1e-3, t, vdq)) > 4.5
        return pres_width, float(np.mean(idd[t < 80e-6]))

    w25, i25 = run_at_temp(25.0, "ds18b20_25c")
    w85, i85 = run_at_temp(85.0, "ds18b20_85c")
    # Datasheet presence pulse spec: 60..240 us, ~100 us at 25 C, wider at 85 C
    assert 70e-6 < w25 < 140e-6
    assert 120e-6 < w85 < 230e-6
    assert w85 > w25 + 30e-6
    assert i85 > i25 + 50e-6
