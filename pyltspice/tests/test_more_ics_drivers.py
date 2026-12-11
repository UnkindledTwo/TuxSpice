"""Verification suite for TuxSpice power/motor drivers, MOSFET gate drivers,
PWM controllers, audio power amplifiers, and TL431 shunt voltage reference."""
import numpy as np
import pytest

from pyltspice import config
from pyltspice.model.asy import load_asy
from pyltspice.model.library import default_library
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice


def _run(tmp_path, netlist, tag):
    if ".lib " not in netlist:
        netlist = netlist.replace(".end", ".lib tuxspice_drivers.lib\n.lib tuxspice_pwm_audio.lib\n.end", 1)
    res = Simulator(netlist, tmp_path / tag).run()
    assert res.ok, res.errors
    return VectorSet(res.plots[0])


def _op(tmp_path, body, tag):
    vs = _run(tmp_path, "* op test\n" + body + ".op\n.end\n", tag)
    return lambda name: float(np.real(vs.get(name))[0])


# ---- 1. Symbol metadata, grid, and library discovery ----

EXPECTED_SYMS = {
    ("Drivers", "ULN2003"): ("tuxspice_drivers.lib", ["IN", "OUT", "COM", "GND"]),
    ("Drivers", "ULN2803"): ("tuxspice_drivers.lib", ["IN", "OUT", "COM", "GND"]),
    ("Drivers", "TD62783"): ("tuxspice_drivers.lib", ["IN", "OUT", "VCC", "GND"]),
    ("Drivers", "TC4420"):  ("tuxspice_drivers.lib", ["IN", "OUT", "VDD", "GND"]),
    ("Drivers", "L293D"):   ("tuxspice_drivers.lib", ["IN1", "IN2", "EN", "OUT1", "OUT2", "VS", "VSS", "GND"]),
    ("Drivers", "L298N"):   ("tuxspice_drivers.lib", ["IN1", "IN2", "EN", "OUT1", "OUT2", "VS", "VSS", "GND"]),
    ("Drivers", "IR2110"):  ("tuxspice_drivers.lib", ["HIN", "LIN", "SD", "VCC", "COM", "VB", "HO", "VS", "LO"]),
    ("Drivers", "IR2104"):  ("tuxspice_drivers.lib", ["IN", "SD", "VCC", "COM", "VB", "HO", "VS", "LO"]),
    ("PWM", "UC3842"):      ("tuxspice_pwm_audio.lib", ["COMP", "VFB", "ISENSE", "RTCT", "GND", "OUT", "VCC", "VREF"]),
    ("PWM", "UC3843"):      ("tuxspice_pwm_audio.lib", ["COMP", "VFB", "ISENSE", "RTCT", "GND", "OUT", "VCC", "VREF"]),
    ("PWM", "UC3844"):      ("tuxspice_pwm_audio.lib", ["COMP", "VFB", "ISENSE", "RTCT", "GND", "OUT", "VCC", "VREF"]),
    ("PWM", "UC3845"):      ("tuxspice_pwm_audio.lib", ["COMP", "VFB", "ISENSE", "RTCT", "GND", "OUT", "VCC", "VREF"]),
    ("PWM", "TL494"):       ("tuxspice_pwm_audio.lib", ["IN1P", "IN1N", "FB", "DTC", "CT", "RT", "GND", "C1", "E1", "E2", "C2", "VCC", "OC", "VREF"]),
    ("Audio", "LM386"):     ("tuxspice_pwm_audio.lib", ["GAIN1", "INN", "INP", "GND", "OUT", "VS", "BYP", "GAIN8"]),
    ("Audio", "TDA2030"):   ("tuxspice_pwm_audio.lib", ["IN+", "IN-", "V-", "OUT", "V+"]),
    ("References", "TL431"): ("tuxspice_pwm_audio.lib", ["REF", "ANODE", "CATHODE"]),
}


@pytest.mark.parametrize("folder,name,libfile,pins", [
    (f, n, lib, p) for (f, n), (lib, p) in sorted(EXPECTED_SYMS.items())
])
def test_symbol_metadata_and_grid(folder, name, libfile, pins):
    sym = load_asy(config.BUNDLED_SYM / folder / f"{name}.asy")
    assert sym.attrs["Value"] == name
    assert sym.attrs["SpiceModel"] == name
    assert sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == libfile
    assert sym.attrs.get("Description", "").strip(), f"{name} missing Description"
    ordered = [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))]
    assert ordered == pins
    for p in sym.pins:
        assert p.x % 16 == 0 and p.y % 16 == 0, f"{name}.{p.name} off 16-grid: ({p.x}, {p.y})"
    assert default_library().get(f"{folder}\\{name}") is not None


# ---- 2. ULN2003 / ULN2803 Darlington sink drivers ----

@pytest.mark.parametrize("part", ["ULN2003", "ULN2803"])
def test_uln2003_uln2803_sink_and_clamp(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 12
* ON channel: 5V input, 47 Ohm load (~230 mA)
Vin_on in_on 0 5
Xon in_on out_on vcc 0 {part}
Rload_on vcc out_on 47
* OFF channel: 0V input, 1k load
Vin_off in_off 0 0
Xoff in_off out_off vcc 0 {part}
Rload_off vcc out_off 1k
* Clamp diode test: inject 50 mA into OUT above COM (12V)
Iclamp 0 out_c 50m
Xc 0 out_c vcc 0 {part}
""", f"uln_{part}")
    # Darlington Vce(sat) ~ 0.8 - 1.35 V
    assert 0.75 < v("v(out_on)") < 1.35
    # Input current via 2.7k resistor: ~(5 - 1.4)/2.7k = 1.33 mA
    iin = -v("i(vin_on)")
    assert 1.0e-3 < iin < 1.7e-3
    # Off channel pulls up to 12V
    assert v("v(out_off)") > 11.95
    # Clamp diode clamps OUT to COM + ~0.8V
    assert 12.4 < v("v(out_c)") < 13.5


# ---- 3. TD62783 high-side source driver ----

def test_td62783_high_side_source(tmp_path):
    v = _op(tmp_path, """
Vcc vcc 0 12
Vin_on in_on 0 5
Xon in_on out_on vcc 0 TD62783
Rload_on out_on 0 50
Vin_off in_off 0 0
Xoff in_off out_off vcc 0 TD62783
Rload_off out_off 0 1k
""", "td62783")
    # Sources ~200 mA with ~1.4-2.0V Darlington saturation drop
    assert 9.8 < v("v(out_on)") < 10.7
    assert v("v(out_off)") < 0.05


# ---- 4. L293D & L298N H-bridge motor drivers ----

@pytest.mark.parametrize("part,rload,min_i", [
    ("L293D", 25, 0.30),
    ("L298N", 4.5, 1.50),
])
def test_hbridge_drivers(tmp_path, part, rload, min_i):
    v = _op(tmp_path, f"""
Vvs vs 0 12
Vvss vss 0 5
Ven_hi en_hi 0 5
Ven_lo en_lo 0 0
* Forward: IN1=5V, IN2=0V
V1 in1f 0 5
V2 in2f 0 0
Xf in1f in2f en_hi o1f o2f vs vss 0 {part}
Rmf o1f o2f {rload}
* Reverse: IN1=0V, IN2=5V
Xr in2f in1f en_hi o1r o2r vs vss 0 {part}
Rmr o1r o2r {rload}
* Disabled: EN=0V
Xd in1f in2f en_lo o1d o2d vs vss 0 {part}
Rmd o1d o2d {rload}
""", f"hb_{part}")
    vdiff_f = v("v(o1f)") - v("v(o2f)")
    vdiff_r = v("v(o1r)") - v("v(o2r)")
    assert 7.0 < vdiff_f < 10.2, f"{part} forward vdiff={vdiff_f}"
    assert vdiff_f / rload > min_i
    assert -10.2 < vdiff_r < -7.0, f"{part} reverse vdiff={vdiff_r}"
    assert abs(v("v(o1d)") - v("v(o2d)")) < 0.05


# ---- 5. IR2110 high/low-side MOSFET gate driver ----

def test_ir2110_level_shifted_and_shutdown(tmp_path):
    v = _op(tmp_path, """
Vvcc vcc 0 12
Vvs vs 0 48
Vbs vb vs 12
* Case 1: HIN=5, LIN=0, SD=0 -> HO=60V (VS+12), LO=0V
Vhin1 hin1 0 5
Vlin1 lin1 0 0
Vsd0 sd0 0 0
X1 hin1 lin1 sd0 vcc 0 vb ho1 vs lo1 IR2110
Rgh1 ho1 vs 1k
Rgl1 lo1 0 1k
* Case 2: HIN=0, LIN=5, SD=0 -> HO=48V (VS), LO=12V
X2 lin1 hin1 sd0 vcc 0 vb ho2 vs lo2 IR2110
Rgh2 ho2 vs 1k
Rgl2 lo2 0 1k
* Case 3: Shutdown SD=5, HIN=5, LIN=5 -> HO=48V, LO=0V
Vsd1 sd1 0 5
X3 hin1 hin1 sd1 vcc 0 vb ho3 vs lo3 IR2110
Rgh3 ho3 vs 1k
Rgl3 lo3 0 1k
""", "ir2110")
    assert v("v(ho1)") > 59.0 and v("v(lo1)") < 0.2
    assert abs(v("v(ho2)") - 48.0) < 0.2 and v("v(lo2)") > 11.5
    assert abs(v("v(ho3)") - 48.0) < 0.2 and v("v(lo3)") < 0.2


# ---- 6. IR2104 half-bridge driver with ~520ns dead-time ----

def test_ir2104_deadtime_and_shutdown(tmp_path):
    vs = _run(tmp_path, """* IR2104 dead-time test
Vvcc vcc 0 12
Vvs vs 0 24
Vbs vb vs 12
Vsd sd 0 5
Vin in 0 PULSE(0 5 1u 10n 10n 4u 10u)
X1 in sd vcc 0 vb ho vs lo IR2104
Cho ho vs 100p
Clo lo 0 100p
.tran 10n 12u uic
.end
""", "ir2104")
    t = np.real(vs.x)
    vho = np.real(vs.get("v(ho)")) - np.real(vs.get("v(vs)"))
    vlo = np.real(vs.get("v(lo)"))
    # Never shoot-through: both never simultaneously > 5V
    assert not np.any((vho > 5.0) & (vlo > 5.0)), "Shoot-through detected!"
    # Both outputs swing properly
    assert np.max(vho) > 11.0 and np.min(vho) < 0.5
    assert np.max(vlo) > 11.0 and np.min(vlo) < 0.5
    # Measure dead-time around the rising edge of IN at t = 1u (LO falls, then HO rises)
    win = (t >= 0.9e-6) & (t <= 2.5e-6)
    tw, vh_w, vl_w = t[win], vho[win], vlo[win]
    t_lo_fall = tw[np.where(vl_w < 6.0)[0][0]]
    t_ho_rise = tw[np.where(vh_w > 6.0)[0][0]]
    deadtime = t_ho_rise - t_lo_fall
    assert 350e-9 < deadtime < 750e-9, f"Unexpected IR2104 dead-time: {deadtime*1e9:.0f} ns"


# ---- 7. TC4420 6A MOSFET gate driver ----

def test_tc4420_fast_6a_drive(tmp_path):
    vs = _run(tmp_path, """* TC4420 capacitive load test
Vvdd vdd 0 12
Vin in 0 PULSE(0 5 100n 5n 5n 300n 1u)
X1 in out vdd 0 TC4420
Cg out 0 2.2n
.tran 2n 500n
.end
""", "tc4420")
    t = np.real(vs.x)
    vout = np.real(vs.get("v(out)"))
    assert np.max(vout) > 11.8 and np.min(vout) < 0.2
    # Rise time 10% -> 90% into 2.2 nF should be fast (< 45 ns, ~2.5 Ohm * 2.2nF * 2.2 ~ 12 ns)
    t10 = t[np.where(vout >= 1.2)[0][0]]
    t90 = t[np.where(vout >= 10.8)[0][0]]
    tr = t90 - t10
    assert tr < 45e-9, f"TC4420 rise time too slow: {tr*1e9:.1f} ns"


# ---- 8. UC3842 / UC3843 / UC3844 / UC3845 PWM controllers ----

def test_uc384x_uvlo_and_vref(tmp_path):
    v = _op(tmp_path, """
* UC3842 at 12V (below 16V UVLO_on -> OFF) and 18V (ON -> 5V VREF)
V12 v12 0 12
V18 v18 0 18
V10 v10 0 10
V6  v6  0 6
X42_off c1 fb1 0 rt1 0 o1 v12 ref42_off UC3842
X42_on  c2 fb2 0 rt2 0 o2 v18 ref42_on  UC3842
* UC3843 at 6V (OFF) and 10V (above 8.4V UVLO_on -> ON)
X43_off c3 fb3 0 rt3 0 o3 v6  ref43_off UC3843
X43_on  c4 fb4 0 rt4 0 o4 v10 ref43_on  UC3843
* Unity-gain error amp check on X42_on: VFB tied to COMP -> 2.5V
Rfb_tie c2 fb2 1k
""", "uc384x_uvlo")
    assert v("v(ref42_off)") < 0.5
    assert 4.90 < v("v(ref42_on)") < 5.10
    assert 2.40 < v("v(fb2)") < 2.60
    assert v("v(ref43_off)") < 0.5
    assert 4.90 < v("v(ref43_on)") < 5.10


@pytest.mark.parametrize("part,vcc,duty_lo,duty_hi", [
    ("UC3843", 12, 0.78, 0.99),  # ~100% max duty
    ("UC3845", 12, 0.38, 0.52),  # 50% max duty
    ("UC3842", 18, 0.78, 0.99),  # ~100% max duty
    ("UC3844", 18, 0.38, 0.52),  # 50% max duty
])
def test_uc384x_oscillator_and_max_duty(tmp_path, part, vcc, duty_lo, duty_hi):
    vs = _run(tmp_path, f"""* {part} oscillator and max duty test
Vvcc vcc 0 {vcc}
X1 comp 0 0 rtct 0 out vcc vref {part}
Rt vref rtct 10k
Ct rtct 0 1n
Rload out 0 1k
.tran 20n 60u uic
.end
""", f"uc_osc_{part}")
    t = np.real(vs.x)
    vout = np.real(vs.get("v(out)"))
    vrtct = np.real(vs.get("v(rtct)"))
    mask = t > 20e-6
    # Oscillator sawtooth swings between ~1.1V and ~2.8V
    assert np.min(vrtct[mask]) < 1.3 and np.max(vrtct[mask]) > 2.6
    # Output swings high and low
    assert np.max(vout[mask]) > vcc - 2.5 and np.min(vout[mask]) < 0.8
    duty = float(np.mean(vout[mask] > vcc * 0.5))
    assert duty_lo <= duty <= duty_hi, f"{part} duty={duty:.3f} not in [{duty_lo}, {duty_hi}]"


def test_uc3843_current_sense_cutoff(tmp_path):
    vs = _run(tmp_path, """* UC3843 1V current-sense threshold test
Vvcc vcc 0 12
Vis isense 0 1.2
X1 comp 0 isense rtct 0 out vcc vref UC3843
Rt vref rtct 10k
Ct rtct 0 1n
Rload out 0 1k
.tran 50n 30u uic
.end
""", "uc3843_isense")
    t = np.real(vs.x)
    vout = np.real(vs.get("v(out)"))
    # With ISENSE = 1.2V (> 1.0V threshold), OUT must stay LOW
    assert np.max(vout[t > 5e-6]) < 0.8


# ---- 9. TL494 voltage-mode PWM controller ----

def test_tl494_push_pull_and_dtc(tmp_path):
    vs = _run(tmp_path, """* TL494 push-pull mode test
Vvcc vcc 0 12
Vdtc dtc 0 1.2
* OC tied to VREF -> push-pull mode (180 deg alternating C1/C2)
X1 0 vref fb dtc ct rt 0 c1 0 0 c2 vcc vref vref TL494
Rt rt 0 10k
Ct ct 0 1n
Rc1 vcc c1 1k
Rc2 vcc c2 1k
.tran 50n 60u uic
.end
""", "tl494_pp")
    t = np.real(vs.x)
    vref = np.real(vs.get("v(vref)"))
    vct = np.real(vs.get("v(ct)"))
    vc1 = np.real(vs.get("v(c1)"))
    vc2 = np.real(vs.get("v(c2)"))
    m = t > 20e-6
    assert 4.90 < np.mean(vref[m]) < 5.10
    assert np.min(vct[m]) < 0.4 and np.max(vct[m]) > 2.9
    # Both C1 and C2 pull low cleanly when ON, and never pull low simultaneously in push-pull
    c1_on = vc1[m] < 4.0
    c2_on = vc2[m] < 4.0
    assert np.mean(c1_on) > 0.15 and np.mean(c2_on) > 0.15
    assert not np.any(c1_on & c2_on), "TL494 push-pull outputs overlapped!"


# ---- 10. LM386 low-voltage audio power amplifier ----

def test_lm386_bias_and_gain_20_vs_200(tmp_path):
    vop = _run(tmp_path, """* LM386 OP
Vvs vs 0 9
Xa g1a 0 0 0 outa vs bypa g8a LM386
.op
.end
""", "lm386_op")
    assert 4.3 < float(np.real(vop.get("v(outa)"))[0]) < 4.7
    assert 4.3 < float(np.real(vop.get("v(bypa)"))[0]) < 4.7

    vac = _run(tmp_path, """* LM386 AC
Vvs vs 0 9
Vin inp 0 0 AC 1m
Xa g1a 0 inp 0 outa vs bypa g8a LM386
Xb g1b 0 inp 0 outb vs bypb g8b LM386
Cgain g1b g8b 10u
.ac dec 10 100 100k
.end
""", "lm386_ac")
    freq = np.real(vac.x)
    idx = int(np.argmin(np.abs(freq - 1000.0)))
    ga = abs(vac.get("v(outa)")[idx]) / 1e-3
    gb = abs(vac.get("v(outb)")[idx]) / 1e-3
    assert 18.0 < ga < 22.0, f"LM386 open gain={ga:.1f}"
    assert 175.0 < gb < 220.0, f"LM386 bypassed gain={gb:.1f}"


# ---- 11. TDA2030 audio power op-amp ----

def test_tda2030_high_current_audio_drive(tmp_path):
    vs = _run(tmp_path, """* TDA2030 4-Ohm speaker drive test
Vp vp 0 15
Vn vn 0 -15
Vin inp 0 SIN(0 0.4 1k)
X1 inp inn vn out vp TDA2030
Rf out inn 22k
Rg inn 0 1k
Rspk out 0 4
.tran 10u 2m
.end
""", "tda2030")
    vout = np.real(vs.get("v(out)"))
    # Gain = 23 * 0.4V = 9.2V peak -> 2.3 A peak into 4 Ohm speaker!
    assert np.max(vout) > 8.5 and np.min(vout) < -8.5


# ---- 12. TL431 programmable shunt reference ----

def test_tl431_shunt_reference(tmp_path):
    v = _op(tmp_path, """
* 1. Direct 2.495V reference (REF tied to CATHODE, ~7.5 mA)
V1 s1 0 10
R1 s1 k1 1k
X1 k1 0 k1 TL431
* 2. Programmable 5.0V shunt regulator (Rtop=10k, Rbot=10k -> 2 * 2.495 = 4.99V)
V2 s2 0 12
R2 s2 k2 470
Rtop k2 ref2 10k
Rbot ref2 0 10k
X2 ref2 0 k2 TL431
* 3. High-current shunt (~50 mA)
V3 s3 0 7.5
R3 s3 k3 100
X3 k3 0 k3 TL431
* 4. Off-state (REF = 1.0V < 2.495V)
V4 s4 0 10
R4 s4 k4 1k
Vref4 ref4 0 1.0
X4 ref4 0 k4 TL431
""", "tl431")
    assert abs(v("v(k1)") - 2.495) < 0.015
    assert abs(v("v(ref2)") - 2.495) < 0.015
    assert abs(v("v(k2)") - 4.990) < 0.04
    assert abs(v("v(k3)") - 2.495) < 0.02
    assert v("v(k4)") > 9.95


# ---- 13. End-to-end schematic (.asc -> netlist -> ngspice) check ----

def test_schematic_roundtrip_auto_emits_libs(tmp_path):
    from pyltspice.model import asc
    from pyltspice.model.netlist import generate_netlist

    sch = asc.parse_asc(
        "Version 4\nSHEET 1 880 680\n"
        "SYMBOL References\\\\TL431 160 160 R0\nSYMATTR InstName U1\n"
        "WIRE 128 160 128 128\nWIRE 128 128 160 128\n"
        "FLAG 160 192 0\nFLAG 160 128 vref\n"
        "SYMBOL Drivers\\\\ULN2003 400 160 R0\nSYMATTR InstName U2\n"
        "FLAG 336 160 vin\nFLAG 464 160 vdrv\nFLAG 400 112 vsup\nFLAG 400 208 0\n"
        "TEXT 0 0 Left 2 !Vsup vsup 0 12\\nRref vsup vref 1k\\nVin vin 0 5\\nRdrv vsup vdrv 100\n"
        "TEXT 0 40 Left 2 !.op\n"
    )
    nl = generate_netlist(sch, default_library()).text
    assert "tuxspice_pwm_audio.lib" in nl
    assert "tuxspice_drivers.lib" in nl
    res = Simulator(nl, tmp_path / "sch_coexist").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    assert abs(float(np.real(vs.get("v(vref)"))[0]) - 2.495) < 0.015
    assert 0.7 < float(np.real(vs.get("v(vdrv)"))[0]) < 1.3

