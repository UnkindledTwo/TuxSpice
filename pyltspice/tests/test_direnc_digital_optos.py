"""Verification tests for bundled 74HC/74LS logic, CD4007, and optocoupler models & symbols."""
import numpy as np
import pytest

from pyltspice.model import asc
from pyltspice.model.library import default_library
from pyltspice.model.netlist import generate_netlist
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice


# ---------------------------------------------------------------------------
# 1. 74HC / 74LS Logic & CD4007
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("vcc", [2.0, 3.3, 5.0, 6.0])
def test_74hc_gates_truth_table_and_supply_tracking(tmp_path, vcc):
    """74HC00, 74HC02, 74HC04 track VCC from 2 V to 6 V with correct truth tables."""
    nl = (
        f"* 74HC gates at {vcc}V\n"
        f"Vcc vcc 0 {vcc}\n"
        f"Va a 0 PWL(0 0 2u 0 2.02u {vcc} 4u {vcc})\n"
        f"Vb b 0 PWL(0 0 1u 0 1.02u {vcc} 2u {vcc} 2.02u 0 3u 0 3.02u {vcc} 4u {vcc})\n"
        f"Xnand a b y_nand vcc 0 74HC00\n"
        f"Xnor  a b y_nor  vcc 0 74HC02\n"
        f"Xinv  a   y_inv  vcc 0 74HC04\n"
        f".lib tuxspice_74xx.lib\n"
        f".tran 10n 4u\n.end\n"
    )
    res = Simulator(nl, tmp_path / f"hc_{str(vcc).replace('.', '_')}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    sample_t = [0.5e-6, 1.5e-6, 2.5e-6, 3.5e-6]
    expected = {
        "y_nand": [1, 1, 1, 0],
        "y_nor":  [1, 0, 0, 0],
        "y_inv":  [1, 1, 0, 0],
    }
    for node, bits in expected.items():
        y = np.real(vs.get(f"V({node})"))
        for ts, bit in zip(sample_t, bits):
            val = float(np.interp(ts, t, y))
            want = vcc if bit else 0.0
            assert abs(val - want) < 0.05 * vcc, (vcc, node, ts, val, want)


def test_74hc_delay_and_output_impedance(tmp_path):
    """74HC04 has ~8 ns propagation delay and ~50 ohm output impedance."""
    nl = (
        "* 74HC04 delay and Rout\n"
        "Vcc vcc 0 5\n"
        "Va a 0 PULSE(0 5 100n 1n 1n 200n 500n)\n"
        "Xinv1 a y_unloaded vcc 0 74HC04\n"
        "Xinv2 0 y_loaded vcc 0 74HC04\n"
        "Rload y_loaded 0 50\n"
        ".lib tuxspice_74xx.lib\n"
        ".tran 0.5n 200n 0 0.5n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "hc_delay").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    a = np.real(vs.get("V(a)"))
    y = np.real(vs.get("V(y_unloaded)"))
    y_load = np.real(vs.get("V(y_loaded)"))
    t_in = float(t[int(np.argmax(a > 2.5))])
    t_out = float(t[int(np.argmax(y < 2.5))])
    tpd = t_out - t_in
    assert 4e-9 < tpd < 15e-9, f"Expected ~8 ns delay, got {tpd*1e9:.2f} ns"
    # With 50 ohm load and ~50 ohm Rout, output divider gives ~2.5 V
    v_div = float(np.interp(50e-9, t, y_load))
    assert 2.2 < v_div < 2.8, f"Expected ~2.5 V under 50 ohm load, got {v_div:.3f} V"


def test_74ls_gates_truth_table_levels_and_threshold(tmp_path):
    """74LS00/02/04 exhibit TTL levels (Voh ~3.4 V, Vol ~0.2 V) and Vt ~1.4 V."""
    nl = (
        "* 74LS truth table\n"
        "Vcc vcc 0 5\n"
        "Va a 0 PWL(0 0 2u 0 2.02u 5 4u 5)\n"
        "Vb b 0 PWL(0 0 1u 0 1.02u 5 2u 5 2.02u 0 3u 0 3.02u 5 4u 5)\n"
        "Xnand a b y_nand vcc 0 74LS00\n"
        "Xnor  a b y_nor  vcc 0 74LS02\n"
        "Xinv  a   y_inv  vcc 0 74LS04\n"
        ".lib tuxspice_74xx.lib\n"
        ".tran 10n 4u\n.end\n"
    )
    res = Simulator(nl, tmp_path / "ls_gates").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    sample_t = [0.5e-6, 1.5e-6, 2.5e-6, 3.5e-6]
    expected = {
        "y_nand": [1, 1, 1, 0],
        "y_nor":  [1, 0, 0, 0],
        "y_inv":  [1, 1, 0, 0],
    }
    for node, bits in expected.items():
        y = np.real(vs.get(f"V({node})"))
        for ts, bit in zip(sample_t, bits):
            val = float(np.interp(ts, t, y))
            if bit:
                assert 3.1 < val < 3.7, (node, ts, val)
            else:
                assert 0.05 < val < 0.4, (node, ts, val)

    # Check TTL switching threshold Vt ~ 1.4 V via DC sweep
    nl_dc = (
        "* 74LS04 threshold\n"
        "Vcc vcc 0 5\n"
        "Vin a 0 0\n"
        "Xinv a y vcc 0 74LS04\n"
        ".lib tuxspice_74xx.lib\n"
        ".dc Vin 0 5 0.02\n.end\n"
    )
    res_dc = Simulator(nl_dc, tmp_path / "ls_vt").run()
    assert res_dc.ok, res_dc.errors
    p_dc = res_dc.main_plot()
    vin = np.real(p_dc.x)
    vout = np.real(VectorSet(p_dc).get("V(y)"))
    idx = int(np.argmax(vout < 1.8))
    vt = float(vin[idx])
    assert 1.2 < vt < 1.6, f"Expected TTL Vt ~ 1.4 V, got {vt:.3f} V"


def test_cd4007_inverter_and_linear_bias(tmp_path):
    """CD4007 operates both as a rail-to-rail CMOS inverter and self-biased linear stage."""
    nl = (
        "* CD4007 digital + self-bias\n"
        "Vdd vdd 0 10\n"
        "Vin a 0 0\n"
        "Xdig a y_dig vdd 0 CD4007\n"
        "Xamp b b vdd 0 CD4007UB\n"
        ".lib tuxspice_74xx.lib\n"
        ".dc Vin 0 10 0.05\n.end\n"
    )
    res = Simulator(nl, tmp_path / "cd4007").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    vin = np.real(p.x)
    y_dig = np.real(vs.get("V(y_dig)"))
    vbias = float(np.real(vs.get("V(b)"))[0])
    # Rail-to-rail output
    assert y_dig[0] > 9.9
    assert y_dig[-1] < 0.1
    # Switching threshold near VDD/2 = 5 V
    vt = float(vin[int(np.argmax(y_dig < 5.0))])
    assert 4.5 < vt < 5.5, vt
    # Self-biased pair sits at ~VDD/2
    assert 4.5 < vbias < 5.5, vbias


# ---------------------------------------------------------------------------
# 2. Optocouplers & Opto-Drivers
# ---------------------------------------------------------------------------

def test_transistor_optocouplers_ctr_vf_and_saturation(tmp_path):
    """PC817, EL817, 4N25, 4N26, 4N28, 4N29, 6N136 match target Vf, CTR, and saturation."""
    parts = [
        ("PC817",  1.0,  "4pin"),
        ("EL817",  1.0,  "4pin"),
        ("4N25",   0.5,  "5pin_b"),
        ("4N26",   0.5,  "5pin_b"),
        ("4N28",   0.2,  "5pin_b"),
        ("4N29",   2.0,  "5pin_b"),
        ("6N136",  0.4,  "5pin_vcc"),
    ]
    lines = ["* Transistor optocouplers active CTR + Vf", "Vcc vcc 0 5"]
    for idx, (name, _, kind) in enumerate(parts):
        lines.append(f"Iled{idx} 0 a{idx} 10m")
        lines.append(f"Vc{idx} vcc c{idx} 0")
        if kind == "4pin":
            lines.append(f"X{idx} a{idx} 0 c{idx} 0 {name}")
        elif kind == "5pin_b":
            lines.append(f"X{idx} a{idx} 0 c{idx} 0 b{idx} {name}")
        else:
            lines.append(f"X{idx} a{idx} 0 vcc c{idx} 0 {name}")
    # Also test saturation of PC817 with 1 kOhm collector pull-up (10 mA LED -> saturates)
    lines += [
        "Iled_sat 0 a_sat 10m",
        "Rpull vcc c_sat 1k",
        "Xsat a_sat 0 c_sat 0 PC817",
        # Dark current check (If = 0)
        "Rdark vcc c_dark 10k",
        "Xdark 0 0 c_dark 0 PC817",
        ".lib tuxspice_optos.lib",
        ".op",
        ".end",
    ]
    res = Simulator("\n".join(lines) + "\n", tmp_path / "opto_trans").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    for idx, (name, target_ctr, _) in enumerate(parts):
        vf = float(np.real(vs.get(f"V(a{idx})"))[0])
        ic = float(np.real(vs.get(f"I(Vc{idx})"))[0])
        ctr = ic / 10e-3
        assert 1.05 < vf < 1.35, (name, vf)
        assert 0.75 * target_ctr < ctr < 1.3 * target_ctr, (name, ctr, target_ctr)

    v_sat = float(np.real(vs.get("V(c_sat)"))[0])
    v_dark = float(np.real(vs.get("V(c_dark)"))[0])
    assert 0.02 < v_sat < 0.35, f"PC817 saturation Vce={v_sat:.3f} V"
    assert v_dark > 4.95, f"PC817 dark Vc={v_dark:.3f} V"


def test_pc814_ac_input_bidirectional(tmp_path):
    """PC814 conducts symmetrically for both positive and negative LED current."""
    nl = (
        "* PC814 AC-input test\n"
        "Vcc vcc 0 5\n"
        "Ipos 0 ap 10m\n"
        "Vcpos vcc cp 0\n"
        "Xp ap 0 cp 0 PC814\n"
        "Ineg 0 an -10m\n"
        "Vcneg vcc cn 0\n"
        "Xn an 0 cn 0 PC814\n"
        ".lib tuxspice_optos.lib\n"
        ".op\n.end\n"
    )
    res = Simulator(nl, tmp_path / "pc814").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    ic_pos = float(np.real(vs.get("I(Vcpos)"))[0])
    ic_neg = float(np.real(vs.get("I(Vcneg)"))[0])
    assert 3.5e-3 < ic_pos < 6.5e-3, ic_pos
    assert 3.5e-3 < ic_neg < 6.5e-3, ic_neg
    assert abs(ic_pos - ic_neg) < 0.2e-3, (ic_pos, ic_neg)


def test_6n137_high_speed_inverting_logic(tmp_path):
    """6N137 pulls VO low when If > 5 mA and releases VO high when If = 0, with fast switching."""
    nl = (
        "* 6N137 high-speed logic opto\n"
        "Vcc vcc 0 5\n"
        "Iled 0 a PULSE(0 10m 500n 10n 10n 500n 2u)\n"
        "Rpu vcc vo 1k\n"
        "X1 a 0 vcc vo 0 6N137\n"
        ".lib tuxspice_optos.lib\n"
        ".tran 5n 1.8u 0 10n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "opto_6n137").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    vo = np.real(vs.get("V(vo)"))
    assert float(np.interp(250e-9, t, vo)) > 4.8
    assert float(np.interp(750e-9, t, vo)) < 0.25
    assert float(np.interp(1500e-9, t, vo)) > 4.8
    # Propagation delay from 500 ns edge should be < 100 ns (10 Mbps class)
    mask = t >= 500e-9
    t_fall = float(t[mask][int(np.argmax(vo[mask] < 2.5))])
    assert (t_fall - 500e-9) < 100e-9, (t_fall - 500e-9)


def test_h11l1_schmitt_hysteresis(tmp_path):
    """H11L1 exhibits Schmitt-trigger hysteresis with If_on ~ 1.6 mA and If_off ~ 1.2 mA."""
    nl = (
        "* H11L1 hysteresis\n"
        "Vcc vcc 0 5\n"
        "Iled 0 a PWL(0 0 100u 3m 200u 0)\n"
        "Rpu vcc vo 1k\n"
        "X1 a 0 vcc vo 0 H11L1\n"
        ".lib tuxspice_optos.lib\n"
        ".tran 100n 200u 0 200n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "h11l1").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    vo = np.real(vs.get("V(vo)"))
    # Rising current 0..3 mA over 0..100 us -> VO falls at If_on
    rmask = t < 100e-6
    t_on = float(t[rmask][int(np.argmax(vo[rmask] < 2.5))])
    if_on = 3e-3 * (t_on / 100e-6)
    # Falling current 3..0 mA over 100..200 us -> VO rises at If_off
    fmask = t >= 100e-6
    t_off = float(t[fmask][int(np.argmax(vo[fmask] > 2.5))])
    if_off = 3e-3 * (1.0 - (t_off - 100e-6) / 100e-6)
    assert 1.4e-3 < if_on < 1.85e-3, if_on
    assert 1.0e-3 < if_off < 1.4e-3, if_off
    assert (if_on - if_off) > 0.2e-3, (if_on, if_off)


@pytest.mark.parametrize("part,rout_max", [("TLP250", 14.0), ("TLP251", 20.0)])
def test_tlp250_tlp251_gate_driver(tmp_path, part, rout_max):
    """TLP250/TLP251 drive VO non-inverting to VCC/GND with low output impedance."""
    nl = (
        f"* {part} gate driver\n"
        f"Vcc vcc 0 15\n"
        f"Iled 0 a PULSE(0 10m 5u 50n 50n 5u 20u)\n"
        f"X1 a 0 vcc vo 0 {part}\n"
        f"Rload vo 0 100\n"
        f".lib tuxspice_optos.lib\n"
        f".tran 50n 15u\n.end\n"
    )
    res = Simulator(nl, tmp_path / part.lower()).run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    vo = np.real(vs.get("V(vo)"))
    v_low = float(np.interp(2e-6, t, vo))
    v_high = float(np.interp(8e-6, t, vo))
    v_low2 = float(np.interp(13e-6, t, vo))
    assert v_low < 0.2, v_low
    assert v_low2 < 0.2, v_low2
    # Under 100 ohm load, Rout <= rout_max -> V_high >= 15 * 100 / (100 + rout_max)
    assert v_high > 15.0 * 100.0 / (100.0 + rout_max + 2.0), v_high


@pytest.mark.parametrize("part,if_trig", [("MOC3020", 20e-3), ("MOC3021", 12e-3), ("MOC3022", 8e-3)])
def test_moc302x_opto_triac_latch_and_zero_cross_commutation(tmp_path, part, if_trig):
    """MOC3020/21/22 latch bidirectionally on a brief LED pulse and turn off at zero-crossing."""
    # 1 kHz AC (period 1 ms, half-cycles 0..0.5 ms positive, 0.5..1.0 ms negative, 1.0..1.5 ms positive)
    # Trigger briefly at t=100..150 us (positive half-cycle) and t=600..650 us (negative half-cycle);
    # do NOT trigger during 1.0..1.5 ms -> must remain OFF after zero-crossing at 1.0 ms.
    nl = (
        f"* {part} triac test\n"
        f"Vac src 0 SIN(0 30 1k)\n"
        f"Rload src mt2 1k\n"
        f"Iled 0 a PWL(0 0 99u 0 100u {if_trig} 150u {if_trig} 151u 0 "
        f"599u 0 600u {if_trig} 650u {if_trig} 651u 0 1.5m 0)\n"
        f"X1 a 0 0 mt2 {part}\n"
        f".lib tuxspice_optos.lib\n"
        f".tran 2u 1.4m 0 5u\n.end\n"
    )
    res = Simulator(nl, tmp_path / part.lower()).run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    src = np.real(vs.get("V(src)"))
    mt2 = np.real(vs.get("V(mt2)"))
    vload = src - mt2
    # Before first trigger (50 us): OFF -> load voltage ~ 0
    assert abs(float(np.interp(50e-6, t, vload))) < 0.5
    # After first trigger pulse ends (250 us, peak of +half-cycle): LATCHED ON -> vload ~ +30 V
    assert float(np.interp(250e-6, t, vload)) > 25.0
    # After second trigger pulse ends (750 us, peak of -half-cycle): LATCHED ON -> vload ~ -30 V
    assert float(np.interp(750e-6, t, vload)) < -25.0
    # Next positive half-cycle with no trigger (1.25 ms): COMMUTATED OFF -> vload ~ 0
    assert abs(float(np.interp(1.25e-3, t, vload))) < 0.5


# ---------------------------------------------------------------------------
# 3. Bundled Symbol Discovery & Schematic Netlist Integration
# ---------------------------------------------------------------------------

def test_bundled_symbols_discovered_and_simulate(tmp_path):
    """All new 74xx, CD4007, and Optos symbols exist in default_library and simulate cleanly."""
    lib = default_library()
    expected_syms = [
        "74xx/74HC00", "74xx/74HC02", "74xx/74HC04",
        "74xx/74LS00", "74xx/74LS02", "74xx/74LS04",
        "CD4000/CD4007",
        "Optos/PC817", "Optos/EL817", "Optos/PC814",
        "Optos/4N25", "Optos/4N26", "Optos/4N28", "Optos/4N29",
        "Optos/6N136", "Optos/6N137", "Optos/H11L1",
        "Optos/TLP250", "Optos/TLP251",
        "Optos/MOC3020", "Optos/MOC3021", "Optos/MOC3022",
    ]
    for rel in expected_syms:
        sym = lib.get(rel)
        assert sym is not None, f"Missing symbol {rel}"
        assert sym.pins, f"Symbol {rel} has no pins"

    # End-to-end schematic netlist generation + simulation for 74HC00 and PC817
    sch = asc.parse_asc(
        "Version 4\nSHEET 1 880 680\n"
        "SYMBOL 74xx\\\\74HC00 0 0 R0\nSYMATTR InstName U1\n"
        "FLAG -48 -16 a\nFLAG -48 16 b\nFLAG 48 0 y\nFLAG 0 -48 vcc\nFLAG 0 48 0\n"
        "SYMBOL Optos\\\\PC817 256 0 R0\nSYMATTR InstName U2\n"
        "FLAG 192 -16 led_a\nFLAG 192 16 0\nFLAG 320 -16 opto_c\nFLAG 320 16 0\n"
        "TEXT 0 200 Left 2 !Vcc vcc 0 5\\nVa a 0 5\\nVb b 0 5\\nIled 0 led_a 10m\\nRpu vcc opto_c 1k\n"
        "TEXT 0 260 Left 2 !.op\n"
    )
    nl = generate_netlist(sch, lib).text
    assert "XU1 a b y vcc 0 74HC00" in nl
    assert "XU2 led_a 0 opto_c 0 PC817" in nl
    assert "tuxspice_74xx.lib" in nl
    assert "tuxspice_optos.lib" in nl
    res = Simulator(nl, tmp_path / "sch_combo").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    assert float(np.real(vs.get("V(y)"))[0]) < 0.1
    assert float(np.real(vs.get("V(opto_c)"))[0]) < 0.35
