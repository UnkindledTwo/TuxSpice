"""Unit and ngspice simulation tests for the op-amp clone template and fitter."""
import json
from pathlib import Path

import numpy as np
import pytest

from pyltspice import config
from pyltspice.clonegen import fit_opamp, inventory, opamp
from pyltspice.clonegen.opamp import OpAmpParams, classify_opamp_pins, is_supported_opamp, render_opamp
from pyltspice.sim.runner import Simulator

from .conftest import needs_lib, needs_ngspice

STD_5PIN = [(1, "In+"), (2, "In-"), (3, "V+"), (4, "V-"), (5, "OUT")]
VCC_5PIN = [(1, "IN+"), (2, "IN-"), (3, "VCC"), (4, "VEE"), (5, "OUT")]
SHDN_6PIN = [(1, "In+"), (2, "In-"), (3, "V+"), (4, "V-"), (5, "OUT"), (6, "SD")]
SHDN_L_6PIN = [(1, "IN+"), (2, "IN-"), (3, "OUT"), (4, "VCC"), (5, "VEE"), (6, "SHDN_L")]
SDCOM_7PIN = [(1, "_SD"), (2, "IN-"), (3, "IN+"), (4, "V-"), (5, "OUT"), (6, "V+"), (7, "SDCOM")]
SINGLE_SUP_5PIN = [(1, "IN+"), (2, "IN-"), (3, "VDD"), (4, "GND"), (5, "OUT")]
DUAL_8PIN = [
    (1, "+INA"), (2, "-INA"), (3, "OUTA"), (4, "V+"), (5, "V-"),
    (6, "+INB"), (7, "-INB"), (8, "OUTB"),
]
QUAD_14PIN = [
    (1, "+INA"), (2, "-INA"), (3, "OUTA"), (4, "V+"), (5, "V-"),
    (6, "+INB"), (7, "-INB"), (8, "OUTB"),
    (9, "+INC"), (10, "-INC"), (11, "OUTC"),
    (12, "+IND"), (13, "-IND"), (14, "OUTD"),
]
DUAL_SD_10PIN = [
    (1, "+INA"), (2, "-INA"), (3, "OUTA"), (4, "V+"), (5, "V-"),
    (6, "+INB"), (7, "-INB"), (8, "OUTB"), (9, "_SDA"), (10, "_SDB"),
]
GAP_PINS = [(1, "In+"), (2, "In-"), (4, "V+"), (5, "V-"), (7, "OUT")]


# ------------------------------------------------------------------ unit tests (no ngspice / Wine)

def test_classify_opamp_pins_variants():
    pm = classify_opamp_pins(STD_5PIN)
    assert is_supported_opamp(STD_5PIN)
    assert pm.vp == [3] and pm.vn == [4] and not pm.has_en and not pm.unknown
    assert pm.channels == {"": {"inp": 1, "inn": 2, "out": 5}}

    pm2 = classify_opamp_pins(VCC_5PIN)
    assert pm2.vp == [3] and pm2.vn == [4] and pm2.channels[""]["out"] == 5

    pm_sd = classify_opamp_pins(SHDN_6PIN)
    assert pm_sd.has_en and pm_sd.en == [6]

    pm_sdcom = classify_opamp_pins(SDCOM_7PIN)
    assert pm_sdcom.vp == [6] and pm_sdcom.vn == [4]
    assert pm_sdcom.en == [1] and pm_sdcom.sdcom == [7]
    assert pm_sdcom.channels[""] == {"inp": 3, "inn": 2, "out": 5}

    pm_ss = classify_opamp_pins(SINGLE_SUP_5PIN)
    assert is_supported_opamp(SINGLE_SUP_5PIN)
    assert pm_ss.vp == [3] and pm_ss.vn == [4]

    pm_dual = classify_opamp_pins(DUAL_8PIN)
    assert pm_dual.complete_channels() == ["A", "B"]
    assert pm_dual.channels["A"] == {"inp": 1, "inn": 2, "out": 3}
    assert pm_dual.channels["B"] == {"inp": 6, "inn": 7, "out": 8}

    pm_quad = classify_opamp_pins(QUAD_14PIN)
    assert pm_quad.complete_channels() == ["A", "B", "C", "D"]

    pm_dsd = classify_opamp_pins(DUAL_SD_10PIN)
    assert pm_dsd.has_en
    assert pm_dsd.channels["A"]["en"] == 9 and pm_dsd.channels["B"]["en"] == 10

    # Numeric-only pins or non-opamp PGAs are not supported
    assert not is_supported_opamp([(1, "100"), (2, "101"), (3, "102"), (4, "103"), (5, "104")])
    assert not is_supported_opamp([(1, "OUT"), (2, "AGND"), (3, "IN"), (4, "V-"), (5, "G0"), (8, "V+")])


def test_default_en_polarity():
    assert opamp.default_en_active_high("_SHDN") is True
    assert opamp.default_en_active_high("_SD") is True
    assert opamp.default_en_active_high("SHDN_L") is True
    assert opamp.default_en_active_high("EN") is True
    assert opamp.default_en_active_high("SD") is False
    assert opamp.default_en_active_high("SHDN") is False
    assert opamp.default_en_active_high("PD") is False
    assert opamp.default_en_active_high("DIS") is False


def test_render_opamp_structure_and_gaps():
    prm = OpAmpParams(aol=2e5, gbw=5e6, sr=10e6, vos=1e-3, ib=50e-9, iq=1.5e-3)
    text = render_opamp("TEST_OP", GAP_PINS, prm)
    lines = text.splitlines()
    assert lines[0] == ".subckt TEST_OP p1 p2 p3 p4 p5 p6 p7"
    assert lines[-1] == ".ends TEST_OP"
    assert "V_os u_ip p1 0.001" in text
    assert "B_src p4 p7" in text
    assert "B_snk p7 p5" in text

    # Active-low shutdown (en_active_high=False) pulls floating SD to ref (V-)
    prm_sd = OpAmpParams(en_active_high=False, en_thresh=1.4, iq=1e-3, iq_shdn=1e-5)
    t_sd = render_opamp("TEST_SD", SHDN_6PIN, prm_sd)
    assert "R_enpull p6 p4 1e7" in t_sd
    assert "B_en_sh u_en_sh 0" in t_sd

    # Active-high enable with SDCOM pulls floating _SD to V+ and references SDCOM (p7)
    prm_sdcom = OpAmpParams(en_active_high=True, en_thresh=1.5)
    t_sc = render_opamp("TEST_SC", SDCOM_7PIN, prm_sdcom)
    assert "R_enpull p1 p6 1e7" in t_sc
    assert "V(p1,p7)" in t_sc

    # Dual op-amp has separate channel nodes
    t_dual = render_opamp("TEST_DUAL", DUAL_8PIN, prm)
    assert "B_gm_a" in t_dual and "B_gm_b" in t_dual
    assert "B_src_a p4 p3" in t_dual and "B_src_b p4 p8" in t_dual


def test_params_from_and_write_clone(tmp_path: Path):
    meas = {
        "op": {"vos": 2.5e-4, "ib": -15e-9, "iq": 0.8e-3},
        "ac": {"aol": 1.2e6, "gbw": 8.5e6},
        "step": {"sr": 12e6, "voh_drop": 0.12, "vol_drop": 0.08},
        "isc": {"isc": 35e-3},
        "en": {"en_active_high": False, "en_thresh": 1.45, "iq_shdn": 5e-6},
    }
    p = fit_opamp.params_from(meas, SHDN_6PIN)
    assert p.vos == pytest.approx(2.5e-4)
    assert p.ib == pytest.approx(-15e-9)
    assert p.iq == pytest.approx(0.8e-3)
    assert p.aol == pytest.approx(1.2e6)
    assert p.gbw == pytest.approx(8.5e6)
    assert p.sr == pytest.approx(12e6)
    assert p.voh_drop == pytest.approx(0.12)
    assert p.vol_drop == pytest.approx(0.08)
    assert p.isc == pytest.approx(35e-3)
    assert p.en_active_high is False
    assert p.en_thresh == pytest.approx(1.45)
    assert p.iq_shdn == pytest.approx(5e-6)
    assert OpAmpParams.from_json(p.to_json()) == p

    part = inventory.Part(model_file="FAKE_OP.sub", subckt="FAKE_OP", pins=SHDN_6PIN)
    dest = fit_opamp.write_opamp_clone(part, meas, dest=tmp_path / "FAKE_OP.sub")
    assert dest.exists()
    assert ".subckt FAKE_OP p1 p2 p3 p4 p5 p6" in dest.read_text()
    meta = json.loads((tmp_path / "FAKE_OP.sub.json").read_text())
    assert meta["params"]["gbw"] == pytest.approx(8.5e6)
    assert meta["measurements"]["ac"]["aol"] == pytest.approx(1.2e6)


def test_bench_builders():
    part = inventory.Part(model_file="FAKE_OP.sub", subckt="FAKE_OP", pins=SHDN_6PIN)
    pm = classify_opamp_pins(SHDN_6PIN)
    assert ".op" in fit_opamp.bench_op(part, pm, 5.0, -5.0, en_bias=0.0)
    assert ".ac dec" in fit_opamp.bench_ac(part, pm, 5.0, -5.0, en_bias=0.0)
    assert ".dc Vdiff" in fit_opamp.bench_isc(part, pm, 5.0, -5.0, en_bias=0.0)
    net_st, t0, pw = fit_opamp.bench_step(part, pm, 5.0, -5.0, gbw=2e6, en_bias=0.0)
    assert ".tran" in net_st and t0 > 0 and pw > 0
    net_en, v_span, v_tgt = fit_opamp.bench_en(part, pm, 5.0, -5.0)
    assert ".dc Ven" in net_en and v_span > 0 and v_tgt > 0


# ------------------------------------------------------------------ ngspice simulation tests

@needs_ngspice
def test_ngspice_opamp_dc_ac_tran_isc(tmp_path: Path):
    """Verify rendered op-amp matches target Vos, Ib, Iq, Aol, GBW, SR, swing, and Isc in ngspice."""
    prm = OpAmpParams(
        vos=2e-3, ib=50e-9, iq=1.5e-3,
        aol=1e5, gbw=2e6, sr=5e6,
        voh_drop=0.25, vol_drop=0.15,
        isc=30e-3, rout=50.0,
    )
    sub = render_opamp("SIM_OP", STD_5PIN, prm)

    # 1. Operating point: Vos, Ib, Iq
    net_op = f"* op\n{sub}\nVvp vp 0 10\nVvn vn 0 -10\nVib 0 inp 0\nX1 inp out vp vn out SIM_OP\n.op\n.end\n"
    r = Simulator(net_op, tmp_path / "op", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p_op = next(pl for pl in r.plots if pl.analysis == "op")
    vout = float(np.real(p_op.get("v(out)")[0]))
    ib = float(np.real(p_op.get("i(vib)")[0]))
    iq = -float(np.real(p_op.get("i(vvp)")[0]))
    assert vout == pytest.approx(2e-3, abs=5e-5)
    assert ib == pytest.approx(50e-9, rel=0.05)
    assert iq == pytest.approx(1.5e-3, rel=0.05)

    # 2. AC open-loop: Aol and GBW
    net_ac = (
        f"* ac\n{sub}\nVvp vp 0 10\nVvn vn 0 -10\n"
        "Lfb out inn 1G\nVac ac_in 0 DC 0 AC 1\nCac ac_in inn 1G\n"
        "X1 0 inn vp vn out SIM_OP\n.ac dec 20 0.1 100Meg\n.end\n"
    )
    r = Simulator(net_ac, tmp_path / "ac", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p_ac = next(pl for pl in r.plots if pl.analysis == "ac")
    freq = np.real(p_ac.x)
    mag = np.abs(p_ac.get("v(out)"))
    assert float(mag[0]) == pytest.approx(1e5, rel=0.05)
    idx = int(np.nonzero((mag[:-1] >= 1.0) & (mag[1:] < 1.0))[0][0])
    gbw_sim = float(freq[idx])
    assert gbw_sim == pytest.approx(2e6, rel=0.2)

    # 3. Large-signal step: SR, Voh_drop, Vol_drop
    net_tr = (
        f"* tran\n{sub}\nVvp vp 0 10\nVvn vn 0 -10\n"
        "Vin in_s 0 PWL(0 0 2u 0 2.01u 2.5 20u 2.5 20.01u -2.5 40u -2.5)\n"
        "R1 in_s inn 20k\nR2 out inn 100k\nRload out 0 100k\n"
        "X1 0 inn vp vn out SIM_OP\n.tran 0 40u 0 50n\n.end\n"
    )
    r = Simulator(net_tr, tmp_path / "tr", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p_tr = next(pl for pl in r.plots if pl.analysis == "tran")
    t = np.real(p_tr.x)
    vo = np.real(p_tr.get("v(out)"))
    vol = float(np.median(vo[(t >= 12e-6) & (t <= 19e-6)]))
    voh = float(np.median(vo[(t >= 32e-6) & (t <= 39e-6)]))
    assert (10.0 - voh) == pytest.approx(0.25, abs=0.03)
    assert (vol - (-10.0)) == pytest.approx(0.15, abs=0.03)
    # Rising edge after 20u
    mr = t >= 20e-6
    v20, v80 = vol + 0.2 * (voh - vol), vol + 0.8 * (voh - vol)
    t20 = fit_opamp._crossing_time(t[mr], vo[mr], v20, rising=True)
    t80 = fit_opamp._crossing_time(t[mr], vo[mr], v80, rising=True)
    assert t20 is not None and t80 is not None
    sr_sim = (v80 - v20) / (t80 - t20)
    assert sr_sim == pytest.approx(5e6, rel=0.15)

    # 4. Short-circuit current limit
    net_sc = (
        f"* isc\n{sub}\nVvp vp 0 10\nVvn vn 0 -10\n"
        "Vdiff inp 0 0.5\nVisc out 0 0\n"
        "X1 inp 0 vp vn out SIM_OP\n.op\n.end\n"
    )
    r = Simulator(net_sc, tmp_path / "sc", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p_sc = next(pl for pl in r.plots if pl.analysis == "op")
    isc_sim = float(np.real(p_sc.get("i(visc)")[0]))
    assert isc_sim == pytest.approx(30e-3, rel=0.05)


@needs_ngspice
def test_ngspice_opamp_shutdown_and_dual(tmp_path: Path):
    """Verify active-low shutdown (floating=on, high=off) and independent dual channels."""
    prm_sd = OpAmpParams(en_active_high=False, en_thresh=1.5, iq=1e-3, iq_shdn=10e-6)
    sub_sd = render_opamp("SIM_SD", SHDN_6PIN, prm_sd)

    # Floating SD pin -> enabled
    net_flt = (
        f"* flt\n{sub_sd}\nVvp vp 0 5\nVvn vn 0 0\nVin inp 0 2.5\nRload out 0 10k\n"
        "X1 inp out vp vn out nc_sd SIM_SD\n.op\n.end\n"
    )
    r = Simulator(net_flt, tmp_path / "flt", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p = next(pl for pl in r.plots if pl.analysis == "op")
    assert float(np.real(p.get("v(out)")[0])) == pytest.approx(2.5, abs=0.02)

    # SD pulled high (3.3 V above V-) -> disabled, output pulled to 0, iq drops to iq_shdn
    net_off = (
        f"* off\n{sub_sd}\nVvp vp 0 5\nVvn vn 0 0\nVin inp 0 2.5\nVsd sd 0 3.3\nRload out 0 10k\n"
        "X1 inp out vp vn out sd SIM_SD\n.op\n.end\n"
    )
    r = Simulator(net_off, tmp_path / "off", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p = next(pl for pl in r.plots if pl.analysis == "op")
    assert abs(float(np.real(p.get("v(out)")[0]))) < 0.05
    iq_off = -float(np.real(p.get("i(vvp)")[0]))
    assert iq_off < 50e-6

    # Dual op-amp: channel A gain +2, channel B follower
    prm_d = OpAmpParams(aol=1e5, gbw=5e6, sr=10e6)
    sub_d = render_opamp("SIM_DUAL", DUAL_8PIN, prm_d)
    net_d = (
        f"* dual\n{sub_d}\nVvp vp 0 10\nVvn vn 0 -10\n"
        "Va ina 0 1.5\nR1 fba 0 10k\nR2 outa fba 10k\n"
        "Vb inb 0 -2.0\n"
        "X1 ina fba outa vp vn inb outb outb SIM_DUAL\n.op\n.end\n"
    )
    r = Simulator(net_d, tmp_path / "dual", [tmp_path]).run()
    assert r.ok, r.log[-300:]
    p = next(pl for pl in r.plots if pl.analysis == "op")
    assert float(np.real(p.get("v(outa)")[0])) == pytest.approx(3.0, abs=0.02)
    assert float(np.real(p.get("v(outb)")[0])) == pytest.approx(-2.0, abs=0.02)


@needs_lib
def test_extract_supplies_from_real_examples():
    p1 = inventory.Part(
        model_file="LT1013.sub", subckt="LT1013", pins=STD_5PIN,
        examples=["Applications/LT1013.asc"],
    )
    assert fit_opamp.extract_supplies(p1) == (15.0, -15.0)

    p2 = inventory.Part(
        model_file="ADA4097-1.sub", subckt="ADA4097-1", pins=SHDN_6PIN,
        examples=["Applications/ADA4097-1.asc"],
    )
    assert fit_opamp.extract_supplies(p2) == (5.0, -5.0)
