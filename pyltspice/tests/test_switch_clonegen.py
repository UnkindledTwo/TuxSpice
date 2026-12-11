"""Unit and ngspice simulation tests for the analog switch / multiplexer clone generator."""
from pathlib import Path

import numpy as np

from pyltspice.clonegen import fit_switch, switch
from pyltspice.clonegen.inventory import Part
from pyltspice.sim.runner import Simulator
from .conftest import needs_ngspice

ADG1201_PINS = [(1, "Vdd"), (2, "Vss"), (3, "IN"), (4, "S"), (5, "D"), (6, "GND")]
ADG1219_PINS = [(1, "GND"), (2, "VDD"), (3, "IN"), (4, "EN"), (5, "D"), (6, "SA"), (7, "SB"), (8, "VSS")]
ADG1204_PINS = [
    (1, "GND"), (2, "VDD"), (3, "EN"), (4, "A0"), (5, "A1"),
    (6, "D"), (7, "S1"), (8, "S2"), (9, "S3"), (10, "S4"), (11, "VSS"),
]
ADG919_GAPPED_PINS = [(1, "VDD"), (2, "GND"), (3, "IN"), (5, "RFC"), (8, "RF1"), (9, "RF2")]


def test_is_analog_switch_filter():
    spst = Part("ADG1201.sub", subckt="ADG1201", description="Low Capacitance SPST Switch", pins=ADG1201_PINS)
    spdt = Part("ADG1219.sub", subckt="ADG1219", description="iCMOS SPDT Switch", pins=ADG1219_PINS)
    mux4 = Part("ADG1204.sub", subckt="ADG1204", description="4:1 iCMOS Multiplexer", pins=ADG1204_PINS)
    mems = Part("ADGM1001.sub", subckt="ADGM1001", description="SPDT MEMS Switch",
                pins=[(1, "VDD"), (2, "IN"), (3, "RF1"), (4, "RFC"), (5, "GND")])

    assert switch.is_analog_switch(spst)
    assert switch.is_analog_switch(spdt)
    assert switch.is_analog_switch(mux4)
    assert switch.is_analog_switch(mems)

    # Non-switches misfiled under family='switch' must be rejected
    buck = Part("LT1070.sub", subckt="LT1070", description="5A High Efficiency Switching Regulator",
                pins=[(1, "Vc"), (2, "FB"), (3, "GND"), (4, "SW"), (5, "Vin")])
    load_sw = Part("ADP198.sub", subckt="ADP198", description="Logic Controlled 1A High-Side Load Switch",
                   pins=[(1, "Vin"), (2, "En"), (3, "Vout"), (4, "GND")])
    pmic = Part("MAX77659A.sub", subckt="MAX77659A", description="SIMO PMIC with 300mA Switching Charger",
                pins=[(1, "GND"), (2, "CHGIN"), (3, "LXA"), (4, "BST")])
    tia = Part("ADA4351.sub", subckt="ADA4351", description="Compact Precision TIA with internal switches",
               pins=[(1, "IN-"), (2, "IN+"), (3, "AVSS"), (4, "AVDD"), (5, "OUT"), (6, "SWSEL")])

    assert not switch.is_analog_switch(buck)
    assert not switch.is_analog_switch(load_sw)
    assert not switch.is_analog_switch(pmic)
    assert not switch.is_analog_switch(tia)


def test_classify_pins():
    cls = switch.classify_pins(ADG1204_PINS)
    assert [n for _, n in cls["gnd"]] == ["GND"]
    assert [n for _, n in cls["vdd"]] == ["VDD"]
    assert [n for _, n in cls["vss"]] == ["VSS"]
    assert [n for _, n in cls["ctrl"]] == ["EN", "A0", "A1"]
    assert [n for _, n in cls["signal"]] == ["D", "S1", "S2", "S3", "S4"]
    assert cls["other"] == []


def test_params_json_roundtrip():
    prm = switch.SwitchParams(
        channels=[
            switch.Channel(5, 6, {3: 1, 4: 1}, ron=12.5),
            switch.Channel(5, 7, {3: 0, 4: 1}, ron=13.0),
        ],
        ron=12.5, roff=1e9, vth=1.6, vwidth=0.05, t_on=80e-9, t_off=40e-9,
        c_on=12e-12, c_off=4e-12, iq=5e-6,
    )
    rt = switch.SwitchParams.from_json(prm.to_json())
    assert rt == prm
    assert all(isinstance(k, int) for ch in rt.channels for k in ch.cond)


def test_render_switch_gapped_pins_and_asymmetric_delay():
    prm = switch.SwitchParams(
        channels=[
            switch.Channel(5, 8, {3: 1}, ron=2.0),
            switch.Channel(5, 9, {3: 0}, ron=2.0),
        ],
        ron=2.0, t_on=100e-9, t_off=30e-9,
    )
    text = switch.render_switch("ADG919_TEST", ADG919_GAPPED_PINS, prm)
    # SpiceOrder gaps (4, 6, 7) are filled up to max order 9
    assert text.splitlines()[0] == ".subckt ADG919_TEST p1 p2 p3 p4 p5 p6 p7 p8 p9"
    assert text.rstrip().endswith(".ends ADG919_TEST")
    assert "B_dig3 u_d3 0" in text
    assert "B_del0 0 u_c0" in text      # asymmetric break-before-make delay
    assert "B_sw0 p5 p8" in text
    assert "B_sw1 p5 p9" in text
    assert "B_iq p1 p2" in text


def test_truth_table_simplification():
    # Quad SPST (4 control pins): channel 1 depends only on ctrl 10 (don't-cares eliminated)
    ctrl_orders = [10, 11, 12, 13]
    on_set = {
        (1, b1, b2, b3)
        for b1 in (0, 1) for b2 in (0, 1) for b3 in (0, 1)
    }
    conds = fit_switch._simplify_exhaustive(on_set, ctrl_orders)
    assert conds == [{10: 1}]

    # 4:1 Mux with EN: channel S3 ON only when (EN=1, A0=0, A1=1)
    conds_mux = fit_switch._simplify_exhaustive({(1, 0, 1)}, [3, 4, 5])
    assert conds_mux == [{3: 1, 4: 0, 5: 1}]

    # Wide bus (8 independent SPST controls, M > 6)
    states, exhaustive = fit_switch._control_states(8)
    assert not exhaustive and len(states) == 18
    wide_ctrls = list(range(1, 9))
    # Active-high on control index 2 (order 3): ON in all-1 (idx 1) and 1-hot(2) (idx 4), OFF in all-0 (0) & 1-cold(2) (12)
    on_idx = {1, 4} | {2 + 8 + b for b in range(8) if b != 2}
    assert fit_switch._simplify_wide(on_idx, states, wide_ctrls) == [{3: 1}]


def test_params_from_clamping():
    meas = {
        "truth": {
            "channels": [{"pin_a": 4, "pin_b": 5, "cond": {"3": 1}, "ron": 5.0}],
            "ron": 5.0, "roff": 1e15, "iq": 2e-6,
        },
        "vth": {"vth": 1.8},
        "tsw": {"t_on": 90e-9, "t_off": 50e-9},
    }
    prm = fit_switch.params_from(meas)
    assert prm.ron == 5.0
    assert prm.roff == 1e11  # clamped
    assert prm.vth == 1.8
    assert prm.t_on == 90e-9 and prm.t_off == 50e-9
    assert len(prm.channels) == 1 and prm.channels[0].cond == {3: 1}


@needs_ngspice
def test_ngspice_spst_switch(tmp_path: Path):
    """Simulate an SPST switch in ngspice and verify Ron, Roff, and switching."""
    prm = switch.SwitchParams(
        channels=[switch.Channel(4, 5, {3: 1}, ron=10.0)],
        ron=10.0, roff=1e9, vth=1.5, t_on=50e-9, t_off=50e-9, c_on=5e-12, c_off=2e-12,
    )
    sub = switch.render_switch("SPST_SIM", ADG1201_PINS, prm)
    net = (
        f"* SPST test\n{sub}\n"
        "Vdd vdd 0 5\nVss vss 0 -5\n"
        "Vsig s 0 2\nRload d 0 90\n"
        "Vin in 0 PWL(0 0 2u 0 2.01u 3.3 5u 3.3 5.01u 0 8u 0)\n"
        "XU1 vdd vss in s d 0 SPST_SIM\n"
        ".tran 0 8u\n.end\n"
    )
    r = Simulator(net, tmp_path / "spst", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p = next(pl for pl in r.plots if pl.analysis == "tran")
    t, vd = np.real(p.x), np.real(p.get("v(d)"))
    v_off1 = float(np.interp(1.5e-6, t, vd))
    v_on = float(np.interp(4.0e-6, t, vd))
    v_off2 = float(np.interp(7.0e-6, t, vd))
    expected_on = 2.0 * 90.0 / (90.0 + 10.0)  # 1.8 V
    assert abs(v_off1) < 1e-4
    assert abs(v_on - expected_on) < 0.01
    assert abs(v_off2) < 1e-4


@needs_ngspice
def test_ngspice_spdt_switch_with_en(tmp_path: Path):
    """Simulate an SPDT switch with EN and break-before-make in ngspice."""
    prm = switch.SwitchParams(
        channels=[
            switch.Channel(5, 6, {3: 1, 4: 1}, ron=5.0),
            switch.Channel(5, 7, {3: 0, 4: 1}, ron=5.0),
        ],
        ron=5.0, roff=1e9, vth=1.4, t_on=100e-9, t_off=30e-9,
    )
    sub = switch.render_switch("SPDT_SIM", ADG1219_PINS, prm)
    net = (
        f"* SPDT test\n{sub}\n"
        "Vdd vdd 0 15\nVss vss 0 -15\n"
        "Vsa sa 0 4\nVsb sb 0 -4\nRload d 0 95\n"
        "Vin in 0 PWL(0 0 3u 0 3.01u 3.3 6u 3.3 9u 3.3)\n"
        "Ven en 0 PWL(0 3.3 6u 3.3 6.01u 0 9u 0)\n"
        "XU1 0 vdd in en d sa sb vss SPDT_SIM\n"
        ".tran 0 9u\n.end\n"
    )
    r = Simulator(net, tmp_path / "spdt", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p = next(pl for pl in r.plots if pl.analysis == "tran")
    t, vd = np.real(p.x), np.real(p.get("v(d)"))
    # IN=0, EN=1 -> SB (-4V * 95/100 = -3.8V)
    assert abs(float(np.interp(2.0e-6, t, vd)) - (-3.8)) < 0.02
    # IN=1, EN=1 -> SA (+4V * 95/100 = +3.8V)
    assert abs(float(np.interp(5.0e-6, t, vd)) - 3.8) < 0.02
    # EN=0 -> disabled (0V)
    assert abs(float(np.interp(8.0e-6, t, vd))) < 1e-3


@needs_ngspice
def test_ngspice_mux4_selection(tmp_path: Path):
    """Simulate a 4:1 multiplexer stepping through all 4 channels plus EN=0."""
    prm = switch.SwitchParams(
        channels=[
            switch.Channel(6, 7, {3: 1, 4: 0, 5: 0}, ron=10.0),
            switch.Channel(6, 8, {3: 1, 4: 1, 5: 0}, ron=10.0),
            switch.Channel(6, 9, {3: 1, 4: 0, 5: 1}, ron=10.0),
            switch.Channel(6, 10, {3: 1, 4: 1, 5: 1}, ron=10.0),
        ],
        ron=10.0, roff=1e9, vth=1.4, t_on=60e-9, t_off=40e-9,
    )
    sub = switch.render_switch("MUX4_SIM", ADG1204_PINS, prm)
    net = (
        f"* 4:1 Mux test\n{sub}\n"
        "Vdd vdd 0 15\nVss vss 0 -15\n"
        "Vs1 s1 0 1\nVs2 s2 0 2\nVs3 s3 0 3\nVs4 s4 0 4\n"
        "Rload d 0 990\n"
        "Va0 a0 0 PWL(0 0 2u 0 2.01u 3.3 4u 3.3 4.01u 0 6u 0 6.01u 3.3 10u 3.3)\n"
        "Va1 a1 0 PWL(0 0 4u 0 4.01u 3.3 10u 3.3)\n"
        "Ven en 0 PWL(0 3.3 8u 3.3 8.01u 0 10u 0)\n"
        "XU1 0 vdd en a0 a1 d s1 s2 s3 s4 vss MUX4_SIM\n"
        ".tran 0 10u\n.end\n"
    )
    r = Simulator(net, tmp_path / "mux4", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p = next(pl for pl in r.plots if pl.analysis == "tran")
    t, vd = np.real(p.x), np.real(p.get("v(d)"))
    scale = 990.0 / (990.0 + 10.0)
    assert abs(float(np.interp(1.5e-6, t, vd)) - 1.0 * scale) < 0.02
    assert abs(float(np.interp(3.5e-6, t, vd)) - 2.0 * scale) < 0.02
    assert abs(float(np.interp(5.5e-6, t, vd)) - 3.0 * scale) < 0.02
    assert abs(float(np.interp(7.5e-6, t, vd)) - 4.0 * scale) < 0.02
    assert abs(float(np.interp(9.5e-6, t, vd))) < 1e-3
