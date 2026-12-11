"""Verification suite for TuxSpice Robotistan motor/MOSFET drivers,
RS-485/RS-232 interface transceivers, mixed-signal/telecom/display ICs,
RTCs, and serial/parallel memory behavioural models."""
import numpy as np
import pytest

from pyltspice import config
from pyltspice.model.asy import load_asy
from pyltspice.model.library import default_library
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice

LIB = "tuxspice_robotistan_interface.lib"


def _run(tmp_path, netlist, tag):
    if ".lib " not in netlist:
        netlist = netlist.replace(".end", f".lib {LIB}\n.end", 1)
    res = Simulator(netlist, tmp_path / tag).run()
    assert res.ok, res.errors
    return VectorSet(res.plots[0])


def _op(tmp_path, body, tag):
    vs = _run(tmp_path, "* op test\n" + body + ".op\n.end\n", tag)
    return lambda name: float(np.real(vs.get(name))[0])


# ---- 1. Symbol metadata, 16-unit grid, pin order, and library discovery ----

EXPECTED_SYMS = {
    ("Drivers", "TC4427"):   ["INA", "INB", "OUTA", "OUTB", "VDD", "GND"],
    ("Drivers", "TC427"):    ["INA", "INB", "OUTA", "OUTB", "VDD", "GND"],
    ("Drivers", "L293B"):    ["EN12", "IN1", "IN2", "OUT1", "OUT2", "EN34", "IN3", "IN4", "OUT3", "OUT4", "VCC1", "VCC2", "GND"],
    ("Drivers", "L9110S"):   ["IA", "IB", "OA", "OB", "VCC", "GND"],
    ("Drivers", "A3955"):    ["PHASE", "ENABLE", "VREF", "SENSE", "OUTA", "OUTB", "VBB", "VDD", "GND"],
    ("Interface", "MAX485"):  ["RO", "RE_B", "DE", "DI", "GND", "A", "B", "VCC"],
    ("Interface", "MAX487"):  ["RO", "RE_B", "DE", "DI", "GND", "A", "B", "VCC"],
    ("Interface", "MAX1483"): ["RO", "RE_B", "DE", "DI", "GND", "A", "B", "VCC"],
    ("Interface", "MAX1487"): ["RO", "RE_B", "DE", "DI", "GND", "A", "B", "VCC"],
    ("Interface", "SN75176"): ["RO", "RE_B", "DE", "DI", "GND", "A", "B", "VCC"],
    ("Interface", "MAX232"):  ["T1IN", "T2IN", "R1OUT", "R2OUT", "T1OUT", "T2OUT", "R1IN", "R2IN", "VCC", "GND"],
    ("Interface", "MAX3232"): ["T1IN", "T2IN", "R1OUT", "R2OUT", "T1OUT", "T2OUT", "R1IN", "R2IN", "VCC", "GND"],
    ("Interface", "DS14C88"): ["IN", "OUT", "VDD", "VSS", "GND"],
    ("Interface", "DS14C89"): ["IN", "OUT", "VCC", "GND"],
    ("Interface", "AM26C32"): ["INP", "INN", "EN", "EN_B", "OUT", "VCC", "GND"],
    ("Interface", "26C32"):   ["INP", "INN", "EN", "EN_B", "OUT", "VCC", "GND"],
    ("DataConv", "MCP3008"):  ["CH0", "CH1", "CH2", "CH3", "CH4", "CH5", "CH6", "CH7", "VREF", "AGND", "DGND", "VDD", "CLK", "DIN", "DOUT", "CS_B"],
    ("Misc", "CM8870"):       ["INP", "INN", "GS", "VREF", "STQ", "Q1", "Q2", "Q3", "Q4", "TOE", "VDD", "VSS"],
    ("Misc", "MAX7219"):      ["DIN", "CLK", "LOAD", "DOUT", "ISET", "SEG_A", "SEG_B", "SEG_C", "SEG_D", "SEG_E", "SEG_F", "SEG_G", "SEG_DP", "DIG0", "DIG1", "DIG2", "DIG3", "DIG4", "DIG5", "DIG6", "DIG7", "VCC", "GND"],
    ("Misc", "XD7219"):       ["DIN", "CLK", "LOAD", "DOUT", "ISET", "SEG_A", "SEG_B", "SEG_C", "SEG_D", "SEG_E", "SEG_F", "SEG_G", "SEG_DP", "DIG0", "DIG1", "DIG2", "DIG3", "DIG4", "DIG5", "DIG6", "DIG7", "VCC", "GND"],
    ("Misc", "DS1307"):       ["X1", "X2", "VBAT", "GND", "SDA", "SCL", "SQW", "VCC"],
    ("Misc", "DS1302"):       ["VCC1", "VCC2", "X1", "X2", "GND", "CE", "IO", "SCLK"],
    ("Memory", "AT24C01"):    ["A0", "A1", "A2", "WP", "SDA", "SCL", "VCC", "GND"],
    ("Memory", "AT24C02"):    ["A0", "A1", "A2", "WP", "SDA", "SCL", "VCC", "GND"],
    ("Memory", "AT24C04"):    ["A0", "A1", "A2", "WP", "SDA", "SCL", "VCC", "GND"],
    ("Memory", "AT24C32"):    ["A0", "A1", "A2", "WP", "SDA", "SCL", "VCC", "GND"],
    ("Memory", "AT24C64"):    ["A0", "A1", "A2", "WP", "SDA", "SCL", "VCC", "GND"],
    ("Memory", "AT24C128"):   ["A0", "A1", "A2", "WP", "SDA", "SCL", "VCC", "GND"],
    ("Memory", "93C46"):      ["CS", "SK", "DI", "DO", "VCC", "GND"],
    ("Memory", "27C32"):      ["CE_B", "OE_B", "A0", "A1", "A2", "A3", "D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "VCC", "GND"],
    ("Memory", "27C64"):      ["CE_B", "OE_B", "A0", "A1", "A2", "A3", "D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "VCC", "GND"],
    ("Memory", "27C1001"):    ["CE_B", "OE_B", "A0", "A1", "A2", "A3", "D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "VCC", "GND"],
    ("Memory", "28C256"):     ["CE_B", "OE_B", "WE_B", "A0", "A1", "A2", "A3", "D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "VCC", "GND"],
    ("Memory", "28F020"):     ["CE_B", "OE_B", "WE_B", "A0", "A1", "A2", "A3", "D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "VCC", "GND"],
}


@pytest.mark.parametrize("folder,name,pins", [
    (f, n, p) for (f, n), p in sorted(EXPECTED_SYMS.items())
])
def test_symbol_metadata_and_grid(folder, name, pins):
    sym = load_asy(config.BUNDLED_SYM / folder / f"{name}.asy")
    assert sym.attrs["Value"] == name
    assert sym.attrs["SpiceModel"] == name
    assert sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == LIB
    assert sym.attrs.get("Description", "").strip(), f"{name} missing Description"
    ordered = [p.name for p in sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))]
    assert ordered == pins
    for p in sym.pins:
        assert p.x % 16 == 0 and p.y % 16 == 0, f"{name}.{p.name} off 16-grid: ({p.x}, {p.y})"
    assert default_library().get(f"{folder}\\{name}") is not None


# ---- 2. Motor & MOSFET Drivers ----

@pytest.mark.parametrize("part", ["TC4427", "TC427"])
def test_tc4427_tc427_switching(tmp_path, part):
    vs = _run(tmp_path, f"""* {part} dual MOSFET driver transient
Vdd vdd 0 12
Vina ina 0 PULSE(0 5 100n 2n 2n 400n 1u)
Vinb inb 0 PULSE(5 0 100n 2n 2n 400n 1u)
X1 ina inb outa outb vdd 0 {part}
Cla outa 0 1n
Clb outb 0 1n
.tran 2n 800n
.end
""", f"mosdrv_{part}")
    t = vs.x
    va = np.real(vs.get("v(outa)"))
    vb = np.real(vs.get("v(outb)"))
    # Before pulse: A low, B high
    m0 = t < 80e-9
    assert np.mean(va[m0]) < 0.2
    assert np.mean(vb[m0]) > 11.8
    # During pulse: A high, B low
    m1 = (t > 250e-9) & (t < 450e-9)
    assert np.mean(va[m1]) > 11.8
    assert np.mean(vb[m1]) < 0.2
    # Rise time 10% -> 90% on OUTA into 1 nF should be fast (~10-80 ns)
    idx10 = np.argmax(va >= 1.2)
    idx90 = np.argmax(va >= 10.8)
    tr = t[idx90] - t[idx10]
    assert 5e-9 < tr < 80e-9


def test_l293b_quad_half_h_and_no_clamp_diodes(tmp_path):
    v = _op(tmp_path, """
Vcc1 vcc1 0 5
Vcc2 vcc2 0 12
* Pair 1-2: enabled, forward (IN1=5, IN2=0)
Ven12 en12 0 5
Vin1 in1 0 5
Vin2 in2 0 0
* Pair 3-4: disabled (EN34=0) -> High-Z
Ven34 en34 0 0
Vin3 in3 0 5
Vin4 in4 0 0
X1 en12 in1 in2 out1 out2 en34 in3 in4 out3 out4 vcc1 vcc2 0 L293B
Rmot12 out1 out2 20
* Weak bias to mid-rail on disabled pair 3-4 to verify High-Z
Vmid mid 0 6
Rbias3 out3 mid 10k
Rbias4 out4 mid 10k
* Verify NO internal clamp diodes: inject 2 mA into disabled OUT3 (above VCC2 via second instance)
X2 0 0 0 o1c o2c 0 0 0 o3c o4c vcc1 vcc2 0 L293B
Iinj 0 o1c 2m
Rlim o1c vcc2 2k
""", "l293b")
    # Pair 1-2 active forward: V(out1) high (~10.5V), V(out2) low (~1.2V)
    assert v("v(out1)") > 9.5
    assert v("v(out2)") < 2.0
    assert (v("v(out1)") - v("v(out2)")) > 8.0
    # Pair 3-4 High-Z: pulled to 6 V by 10k resistors
    assert 5.8 < v("v(out3)") < 6.2
    assert 5.8 < v("v(out4)") < 6.2
    # No clamp diode: o1c rises to VCC2 + 2mA * 2k = 16 V (a clamp diode would cap it ~12.8 V)
    assert v("v(o1c)") > 15.0


def test_l9110s_forward_reverse_brake(tmp_path):
    v = _op(tmp_path, """
Vcc vcc 0 9
* Forward: IA=5, IB=0
Xf 5v 0 oaf obf vcc 0 L9110S
Rf oaf obf 20
* Reverse: IA=0, IB=5
Xr 0 5v oar obr vcc 0 L9110S
Rr oar obr 20
* Brake (both low): IA=0, IB=0
Xb 0 0 oab obb vcc 0 L9110S
Rb oab obb 20
V5 5v 0 5
""", "l9110s")
    assert v("v(oaf)") - v("v(obf)") > 7.0
    assert v("v(obr)") - v("v(oar)") > 7.0
    assert abs(v("v(oab)") - v("v(obb)")) < 0.1
    assert v("v(oab)") < 0.6


def test_a3955_direction_enable_and_current_limit(tmp_path):
    v = _op(tmp_path, """
Vbb vbb 0 12
Vdd vdd 0 5
V5  hi  0 5
* Forward with current regulation: VREF=2.0V -> Vtrip=0.25V, Rsense=0.5 Ohm -> Itrip ~0.50 A
Vvref vref 0 2.0
Xfwd hi hi vref sns_f oaf obf vbb vdd 0 A3955
Rsns_f sns_f 0 0.5
Rmot_f oaf obf 8
* Reverse with low Rsense (unthrottled)
Xrev 0 hi vref sns_r oar obr vbb vdd 0 A3955
Rsns_r sns_r 0 0.05
Rmot_r oar obr 20
* Disabled (ENABLE=0 -> High-Z)
Xdis hi 0 vref sns_d oad obd vbb vdd 0 A3955
Rsns_d sns_d 0 0.5
Vmid mid 0 6
Rhd1 oad mid 10k
Rhd2 obd mid 10k
""", "a3955")
    # Forward current regulated near VREF/(8*Rsense) = 0.50 A -> V(sns_f) ~ 0.25 V
    assert 0.20 < v("v(sns_f)") < 0.30
    assert v("v(oaf)") > v("v(obf)")
    # Reverse direction
    assert v("v(obr)") - v("v(oar)") > 8.0
    # Disabled High-Z
    assert 5.8 < v("v(oad)") < 6.2
    assert 5.8 < v("v(obd)") < 6.2


# ---- 3. RS-485 / RS-232 / Line Drivers & Receivers ----

@pytest.mark.parametrize("part", ["MAX485", "MAX487", "MAX1483", "MAX1487", "SN75176"])
def test_rs485_tx_rx_and_tristate(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 5
* TX mode: DE=5, RE_B=0, DI=5 -> A>B (Vod > 1.5V into 54 Ohm) and RO=5
Xtx1 ro1 0 vcc vcc 0 a1 b1 vcc {part}
Rt1 a1 b1 54
* TX mode: DE=5, RE_B=0, DI=0 -> A<B (Vod < -1.5V) and RO=0
Xtx0 ro0 0 vcc 0 0 a0 b0 vcc {part}
Rt0 a0 b0 54
* RX mode + TX tri-state: DE=0, RE_B=0, apply +250mV differential -> RO=5
Xrxp rop 0 0 0 0 ap bp vcc {part}
Vbp bp 0 2.5
Vdiffp ap bp 0.25
* RX mode: apply -250mV differential -> RO=0
Xrxn ron 0 0 0 0 an bn vcc {part}
Vbn bn 0 2.5
Vdiffn an bn -0.25
* RX tri-state: DE=0, RE_B=5 -> RO High-Z (pulled to 2.5V by 10k)
Xhz rohz vcc 0 0 0 ap bp vcc {part}
Vmid mid 0 2.5
Rhz rohz mid 10k
""", f"rs485_{part}")
    assert (v("v(a1)") - v("v(b1)")) > 1.5
    assert v("v(ro1)") > 4.5
    assert (v("v(a0)") - v("v(b0)")) < -1.5
    assert v("v(ro0)") < 0.5
    assert v("v(rop)") > 4.5
    assert v("v(ron)") < 0.5
    assert 2.3 < v("v(rohz)") < 2.7


def test_rs485_slew_rate_limiting(tmp_path):
    """MAX487 / MAX1483 / MAX1487 must have noticeably slower TX edges than MAX485."""
    vs = _run(tmp_path, """* RS-485 slew rate comparison
Vcc vcc 0 5
Vdi di 0 PULSE(0 5 100n 2n 2n 2u 4u)
Xfast rof vcc vcc di 0 af bf vcc MAX485
Rtf af bf 54
Xslow ros vcc vcc di 0 as bs vcc MAX487
Rts as bs 54
.tran 5n 2u
.end
""", "rs485_slew")
    t = vs.x
    vfast = np.real(vs.get("v(af)")) - np.real(vs.get("v(bf)"))
    vslow = np.real(vs.get("v(as)")) - np.real(vs.get("v(bs)"))
    # Measure 10% -> 90% rise time of differential output
    def rise_time(sig):
        lo, hi = np.min(sig), np.max(sig)
        t10 = t[np.argmax(sig >= lo + 0.1 * (hi - lo))]
        t90 = t[np.argmax(sig >= lo + 0.9 * (hi - lo))]
        return t90 - t10
    assert rise_time(vslow) > 5 * rise_time(vfast)


@pytest.mark.parametrize("part,vcc,min_swing", [
    ("MAX232", 5.0, 7.5),
    ("MAX3232", 3.3, 4.5),
])
def test_max232_max3232_level_shift_and_inversion(tmp_path, part, vcc, min_swing):
    v = _op(tmp_path, f"""
Vcc vcc 0 {vcc}
Vt1in t1in 0 {vcc}
Vt2in t2in 0 0
Vr1in r1in 0 6
Vr2in r2in 0 -6
X1 t1in t2in r1out r2out t1out t2out r1in r2in vcc 0 {part}
Rlt1 t1out 0 5k
Rlt2 t2out 0 5k
""", f"rs232_{part}")
    # Inverting drivers: T1IN=H -> T1OUT negative; T2IN=L -> T2OUT positive
    assert v("v(t1out)") < -min_swing
    assert v("v(t2out)") > min_swing
    # Inverting receivers: R1IN=+6V -> R1OUT~0V; R2IN=-6V -> R2OUT~VCC
    assert v("v(r1out)") < 0.3
    assert v("v(r2out)") > vcc - 0.3


def test_ds14c88_and_ds14c89_with_hysteresis(tmp_path):
    # DC test for DS14C88
    v = _op(tmp_path, """
Vdd vdd 0 12
Vss vss 0 -12
Vhi hi 0 5
X1 hi out_l vdd vss 0 DS14C88
X2 0  out_h vdd vss 0 DS14C88
Rl1 out_l 0 5k
Rl2 out_h 0 5k
""", "ds14c88")
    assert v("v(out_l)") < -9.5
    assert v("v(out_h)") > 9.5

    # Transient triangle sweep for DS14C89 to verify inverting receiver + hysteresis
    vs = _run(tmp_path, """* DS14C89 hysteresis sweep
Vcc vcc 0 5
Vin in 0 PWL(0 -3 10u 5 20u -3)
X1 in out vcc 0 DS14C89
.tran 50n 20u
.end
""", "ds14c89_hyst")
    t = vs.x
    vin = np.real(vs.get("v(in)"))
    vout = np.real(vs.get("v(out)"))
    up = t <= 10e-6
    dn = t >= 10e-6
    # Rising input crosses Vit+ (output falls below 2.5V)
    vit_plus = vin[up][np.argmax(vout[up] < 2.5)]
    # Falling input crosses Vit- (output rises above 2.5V)
    vit_minus = vin[dn][np.argmax(vout[dn] > 2.5)]
    assert vit_plus - vit_minus > 0.4


@pytest.mark.parametrize("part", ["AM26C32", "26C32"])
def test_am26c32_diff_and_enable(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 5
Vcm cm 0 2.5
Vp inp cm 0.25
Vn inn cm -0.25
* Enabled via EN=5 (EN_B=5): INP>INN -> OUT=5
X1 inp cm vcc vcc out1 vcc 0 {part}
* Enabled via EN_B=0 (EN=0): INN<CM (diff -0.25V) -> OUT=0
X2 inn cm 0 0 out2 vcc 0 {part}
* Disabled: EN=0 AND EN_B=5 -> High-Z (pulled to 2.5V by 10k)
X3 inp cm 0 vcc out3 vcc 0 {part}
Rhz out3 cm 10k
""", f"am26c32_{part}")
    assert v("v(out1)") > 4.5
    assert v("v(out2)") < 0.5
    assert 2.3 < v("v(out3)") < 2.7


# ---- 4. Mixed-Signal / Telecom / Display ----

def test_mcp3008_adc_behaviour(tmp_path):
    v = _op(tmp_path, """
Vdd vdd 0 5
Vvref vref 0 4.096
* Case 1: CH0 = 3.0V (> VREF/2), CS_B = 0 -> DOUT = HIGH
Vch_hi ch_hi 0 3.0
Xhi ch_hi 0 0 0 0 0 0 0 vref 0 0 vdd 0 0 dout_hi 0 MCP3008
* Case 2: CH0 = 1.0V (< VREF/2), CS_B = 0 -> DOUT = LOW
Vch_lo ch_lo 0 1.0
Xlo ch_lo 0 0 0 0 0 0 0 vref 0 0 vdd 0 0 dout_lo 0 MCP3008
* Case 3: CS_B = 5 -> DOUT High-Z (pulled to 2.5V)
Xhz ch_hi 0 0 0 0 0 0 0 vref 0 0 vdd 0 0 dout_hz vdd MCP3008
Vmid mid 0 2.5
Rhz dout_hz mid 10k
""", "mcp3008")
    assert v("v(dout_hi)") > 4.5
    assert v("v(dout_lo)") < 0.5
    assert 2.3 < v("v(dout_hz)") < 2.7
    # VREF draws ~4.096 / 5k * 3 instances ≈ 2.46 mA
    ivref = -v("i(vvref)")
    assert 2.0e-3 < ivref < 3.0e-3


def test_cm8870_dtmf_receiver(tmp_path):
    # Test VREF=VDD/2, inverting input op-amp gain (-R2/R1 = -2), tone-valid STQ, and TOE 3-state
    vs = _run(tmp_path, """* CM8870 DTMF test
Vdd vdd 0 5
* Active tone instance (TOE=5V)
Vin_ac src 0 SIN(0 0.25 1k)
Cin src in_ac 1u
R1 in_ac inn 10k
R2 inn gs 20k
X1 vref inn gs vref stq q1 q2 q3 q4 vdd vdd 0 CM8870
* Silent instance with TOE=0 (High-Z Q1..Q4)
Rfb_s inn_s gs_s 10k
X2 vref_s inn_s gs_s vref_s stq_s q1s q2s q3s q4s 0 vdd 0 CM8870
Vmid mid 0 2.5
Rhz q1s mid 10k
.tran 50u 8m
.end
""", "cm8870")
    t = vs.x
    m = t > 4e-3
    vref = np.real(vs.get("v(vref)"))
    gs = np.real(vs.get("v(gs)"))
    stq = np.real(vs.get("v(stq)"))
    stq_s = np.real(vs.get("v(stq_s)"))
    q1 = np.real(vs.get("v(q1)"))
    q2 = np.real(vs.get("v(q2)"))
    q1s = np.real(vs.get("v(q1s)"))
    # VREF = VDD/2 = 2.5 V
    assert 2.4 < np.mean(vref[m]) < 2.6
    # Inverting gain -2 on 0.25V peak -> ~0.5V peak on GS around VREF
    gs_pk = np.max(np.abs(gs[m] - vref[m]))
    assert 0.35 < gs_pk < 0.65
    # Tone valid STQ asserted HIGH on active instance, LOW on silent instance
    assert np.mean(stq[m]) > 4.5
    assert np.mean(stq_s[m]) < 0.5
    # TOE=H drives Q1=H, Q2=L; TOE=L puts Q1s in High-Z (~2.5V)
    assert np.mean(q1[m]) > 4.5
    assert np.mean(q2[m]) < 0.5
    assert 2.3 < np.mean(q1s[m]) < 2.7


@pytest.mark.parametrize("part", ["MAX7219", "XD7219"])
def test_max7219_xd7219_iset_and_led_drive(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 5
* RSET = 19k -> I_RSET ~ (5 - 1.2)/19k = 0.20 mA -> I_SEG ~ 20 mA
Rset vcc iset 19k
Vdin din 0 5
X1 din 0 0 dout iset sega segb segc segd sege segf segg segdp
+ dig0 dig1 dig2 dig3 dig4 dig5 dig6 dig7 vcc 0 {part}
* Model LED load between SEG_A and DIG0 (~2V forward drop via voltage source + 10 Ohm)
Vled sega led_k 2.0
Rled led_k dig0 10
""", f"led_{part}")
    assert 1.1 < v("v(iset)") < 1.3
    iseg = v("i(vled)")
    assert 15e-3 < iseg < 25e-3
    assert v("v(dig0)") < 0.3
    assert v("v(dout)") > 4.5


# ---- 5. RTC & Memory ----

def test_ds1307_sqw_and_vbat_switchover(tmp_path):
    # 1 Hz SQW square wave in transient
    vs = _run(tmp_path, """* DS1307 1 Hz SQW test
Vcc vcc 0 5
Vbat vbat 0 3
Rpu vcc sqw 10k
X1 x1 x2 vbat 0 sda scl sqw vcc DS1307
.tran 10m 1.5
.end
""", "ds1307_sqw")
    sqw = np.real(vs.get("v(sqw)"))
    assert np.max(sqw) > 4.7
    assert np.min(sqw) < 0.3

    # VBAT switchover: when VCC=0, VBAT supplies backup current (~0.5 uA)
    v = _op(tmp_path, """
Vcc vcc 0 0
Vbat vbat 0 3
X1 x1 x2 vbat 0 sda scl sqw vcc DS1307
""", "ds1307_bat")
    ibat = -v("i(vbat)")
    assert 0.2e-6 < ibat < 2.0e-6


def test_ds1302_switchover_and_io_tristate(tmp_path):
    v = _op(tmp_path, """
* Primary VCC2=5V active, backup VCC1=3V standby
Vvcc1 vcc1 0 3
Vvcc2 vcc2 0 5
Vce ce 0 5
Vsclk sclk 0 5
X1 vcc1 vcc2 x1 x2 0 ce io sclk DS1302
* Second instance with CE=0 (IO High-Z) and VCC2=0 (switched to VCC1=3V)
Vvcc1b vcc1b 0 3
X2 vcc1b 0 x1b x2b 0 0 iob 0 DS1302
Vmid mid 0 1.5
Rhz iob mid 10k
""", "ds1302")
    # Active VCC2 draws ~1 mA, VCC1 standby < 5 uA
    assert 0.5e-3 < -v("i(vvcc2)") < 2.0e-3
    assert -v("i(vvcc1)") < 5e-6
    # IO driven HIGH when CE=H & SCLK=H
    assert v("v(io)") > 4.5
    # Backup mode: VCC1 supplies active current, IO High-Z when CE=0
    assert 0.1e-3 < -v("i(vvcc1b)") < 1.0e-3
    assert 1.3 < v("v(iob)") < 1.7


@pytest.mark.parametrize("part", ["AT24C01", "AT24C02", "AT24C04", "AT24C32", "AT24C64", "AT24C128"])
def test_at24c_i2c_eeprom_bus_and_ack(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 5
* Idle bus: SCL=5V -> SDA High-Z (held at 5V by 4.7k pull-up), standby current uA
Rpu_i vcc sda_i 4.7k
Xidle 0 0 0 0 sda_i vcc vcc 0 {part}
* Active ACK: SCL=0V -> open-drain pulls SDA low (<0.5V), active current mA
Rpu_a vcc sda_a 4.7k
Vcca vcca 0 5
Xack 0 0 0 0 sda_a 0 vcca 0 {part}
""", f"eeprom_{part}")
    assert v("v(sda_i)") > 4.9
    assert v("v(sda_a)") < 0.5
    assert 0.5e-3 < -v("i(vcca)") < 4.0e-3


def test_93c46_microwire_tristate(tmp_path):
    v = _op(tmp_path, """
Vcc vcc 0 5
* CS=5V, DI=5V -> DO=5V
Xhi vcc 0 vcc do_hi vcc 0 93C46
* CS=5V, DI=0V -> DO=0V
Xlo vcc 0 0 do_lo vcc 0 93C46
* CS=0V -> DO High-Z (pulled to 2.5V by 10k)
Xhz 0 0 vcc do_hz vcc 0 93C46
Vmid mid 0 2.5
Rhz do_hz mid 10k
""", "93c46")
    assert v("v(do_hi)") > 4.5
    assert v("v(do_lo)") < 0.5
    assert 2.3 < v("v(do_hz)") < 2.7


@pytest.mark.parametrize("part", ["27C32", "27C64", "27C1001"])
def test_parallel_eprom_read_and_tristate(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 5
* Active read: CE_B=0, OE_B=0, A3..A0 = 0101 (A0=5, A1=0, A2=5, A3=0) -> D=0xA5 (D0=H,D1=L,D2=H,D3=L,D4=L,D5=H,D6=L,D7=H)
Xrd 0 0 vcc 0 vcc 0 d0 d1 d2 d3 d4 d5 d6 d7 vcc 0 {part}
* Disabled (OE_B=5) -> High-Z
Xhz 0 vcc vcc 0 vcc 0 z0 z1 z2 z3 z4 z5 z6 z7 vcc 0 {part}
Vmid mid 0 2.5
Rhz0 z0 mid 10k
Rhz7 z7 mid 10k
""", f"eprom_{part}")
    assert v("v(d0)") > 4.5 and v("v(d1)") < 0.5 and v("v(d2)") > 4.5 and v("v(d3)") < 0.5
    assert v("v(d4)") < 0.5 and v("v(d5)") > 4.5 and v("v(d6)") < 0.5 and v("v(d7)") > 4.5
    assert 2.3 < v("v(z0)") < 2.7
    assert 2.3 < v("v(z7)") < 2.7


@pytest.mark.parametrize("part", ["28C256", "28F020"])
def test_parallel_rw_memory_read_and_tristate(tmp_path, part):
    v = _op(tmp_path, f"""
Vcc vcc 0 5
* Active read: CE_B=0, OE_B=0, WE_B=5, A3..A0 = 1010 (A0=0, A1=5, A2=0, A3=5) -> D=0x5A
Xrd 0 0 vcc 0 vcc 0 vcc d0 d1 d2 d3 d4 d5 d6 d7 vcc 0 {part}
* Write mode (WE_B=0) -> outputs disabled (High-Z)
Xwr 0 0 0 0 vcc 0 vcc z0 z1 z2 z3 z4 z5 z6 z7 vcc 0 {part}
Vmid mid 0 2.5
Rhz0 z0 mid 10k
Rhz5 z5 mid 10k
""", f"memrw_{part}")
    assert v("v(d0)") < 0.5 and v("v(d1)") > 4.5 and v("v(d2)") < 0.5 and v("v(d3)") > 4.5
    assert v("v(d4)") > 4.5 and v("v(d5)") < 0.5 and v("v(d6)") > 4.5 and v("v(d7)") < 0.5
    assert 2.3 < v("v(z0)") < 2.7
    assert 2.3 < v("v(z5)") < 2.7
