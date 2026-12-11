"""Unit tests for the boost behavioral clone generator (boost.py and fit_boost.py)."""
import math
from pathlib import Path

import numpy as np
import pytest

from pyltspice.clonegen import bench as B
from pyltspice.clonegen import boost, fit_boost


def test_boost_pin_aliases_and_intvcc_fallback():
    pins = [
        (1, "SW"), (2, "PGND"), (3, "VBAT"), (4, "PWM"),
        (5, "VCC"), (6, "RT"), (7, "VC"), (8, "FB"),
        (9, "_SD"), (10, "SGND"), (11, "POUT"), (12, "CAP"),
    ]
    chans, unk = boost.map_pins(pins)
    r = chans[""]
    assert r["sw"] == [1]
    assert r["gnd"] == [2, 10]
    assert r["vin"] == [3]
    assert r["mode"] == [4]
    assert r["intvcc"] == [5]
    assert r["en"] == [9]
    assert r["vout"] == [11]
    assert unk == [(12, "CAP")]

    # Part with only VCC (no VIN pin): vin falls back to intvcc and B_icc is omitted
    vcc_only = [(1, "VCC"), (2, "SW"), (3, "FB"), (4, "GND")]
    text = boost.subckt("VCC_BOOST", vcc_only, boost.Params(channels={"": boost.Channel(sync=False)}))
    assert "B_iq p1 p4" in text
    assert "B_icc" not in text


def test_boost_subckt_ports_and_maxstep():
    pins = [(1, "VOUT"), (2, "FB"), (3, "VIN"), (5, "SW"), (7, "EN"), (11, "GND")]
    prm = boost.Params(channels={"": boost.Channel(fsw=1.2e6, sync=True)})
    text = boost.subckt("ADP1607_T", pins, prm)
    lines = text.splitlines()
    assert lines[0] == ".subckt ADP1607_T " + " ".join(f"p{i}" for i in range(1, 12))
    assert "(step-up, peak current mode)" in lines[1]
    assert "tuxspice: maxstep=" in lines[2]
    assert lines[-1] == ".ends ADP1607_T"
    # Low-Vin knee at 0.3 V
    assert "(V(p3,p11)-0.3)/0.1" in text


def test_boost_sync_vs_ext_diode_switches():
    pins_with_vout = [(1, "VIN"), (2, "SW"), (3, "VOUT"), (4, "FB"), (5, "GND")]

    # Sync rectifier enabled -> emits B_ls, B_hs, D_hb, and diode-emulation latch B_z
    text_sync = boost.subckt("SYNC_B", pins_with_vout, boost.Params(channels={"": boost.Channel(sync=True)}))
    assert "Bc0ls p2 p5" in text_sync
    assert "Bc0hs p2 p3" in text_sync
    assert "Dc0hb p2 p3 c0dbody" in text_sync
    assert "Bc0z 0 c0z" in text_sync
    assert "(-V(p2,p3)-0.01)/0.002" in text_sync

    # External diode (sync=False) even with VOUT/Sense pin -> omits B_hs, D_hb, B_z
    text_ext = boost.subckt("EXT_B", pins_with_vout, boost.Params(channels={"": boost.Channel(sync=False)}))
    assert "Bc0ls p2 p5" in text_ext
    assert "Bc0hs" not in text_ext
    assert "Dc0hb" not in text_ext
    assert "Bc0z" not in text_ext


def test_boost_rt_ss_ith_pg_en_options():
    pins = [
        (1, "VIN"), (2, "SW"), (3, "VOUT"), (4, "FB"), (5, "EN"),
        (6, "SS"), (7, "RT"), (8, "COMP"), (9, "PG"), (10, "INTVCC"), (11, "GND"),
    ]
    c = boost.Channel(rt_k=0.0, iss=0.0, tss=2e-3, en_pullup=2.4, en_active_low=True)
    text = boost.subckt("OPT_B", pins, boost.Params(channels={"": c}))
    assert "V_rt" not in text and "B_rt" not in text
    assert "Bc0ssi" in text and "Bc0ss " not in text
    assert "Bc0enpu p11 p5 I=(min(2.4,max(V(p1,p11),0))-V(p5,p11))/1e6" in text
    assert "(1-V(c0_en))*V(U_uv)" in text
    assert "Bc0pg p9 p11" in text
    assert "B_icc p11 p10" in text
    # External ITH pin -> no internal Rc/Cc
    assert "Rc0rc" not in text

    # With rt_k > 0 -> emits V_rt and B_rt
    c_rt = boost.Channel(rt_k=1e10, rt_v=1.2)
    text_rt = boost.subckt("OPT_RT", pins, boost.Params(channels={"": c_rt}))
    assert "V_rt p7 rt_x 0" in text_rt
    assert "B_rt rt_x p11 V=1.2" in text_rt


def test_out_node_vout_pin_vs_external_diode():
    # External diode only (no VOUT pin, like ADP1613)
    pins_ext = [(1, "VIN"), (2, "SW"), (3, "FB"), (4, "GND")]
    lines_ext = [
        "V1 IN 0 5",
        "L1 IN SWN 10u",
        "D1 SWN OUT MBRS130L",
        "C1 OUT 0 10u",
        "XU1 IN SWN FBN 0 EXTBOOST",
        ".tran 1m",
        ".end",
    ]
    ex_ext = B.Example(Path("ext.asc"), lines_ext, 4, ["IN", "SWN", "FBN", "0"], pins_ext,
                       {"": {"vin": "IN", "sw": "SWN", "fb": "FBN", "gnd": "0"}})
    assert fit_boost._out_node(ex_ext) == "OUT"
    assert fit_boost._has_ext_diode(ex_ext, "SWN") is True
    assert "V(OUT)" in fit_boost._saves(ex_ext)

    # VOUT pin present (like LTC3525-3.3)
    pins_sync = [(1, "VIN"), (2, "SW"), (3, "VOUT"), (4, "GND")]
    ex_sync = B.Example(Path("sync.asc"), ["XU1 IN SWN OUT 0 SYNCBOOST", ".end"], 0,
                        ["IN", "SWN", "OUT", "0"], pins_sync,
                        {"": {"vin": "IN", "sw": "SWN", "vout": "OUT", "gnd": "0"}})
    assert fit_boost._out_node(ex_sync) == "OUT"
    assert fit_boost._has_ext_diode(ex_sync, "SWN") is False


def test_switching_freq_boost_rejects_dcm_ringing():
    fsw = 500e3
    T = 1.0 / fsw
    t = np.linspace(0.0, 200 * T, 40000)
    phase = (t % T) / T
    # Boost SW waveform in DCM:
    #   0.00..0.25: low-side ON -> 0.1 V
    #   0.25..0.50: diode ON    -> 12.4 V
    #   0.50..1.00: DCM ringing around Vin=3.3 V with 2.2 V peak amplitude at 6*fsw
    vsw = np.where(
        phase < 0.25,
        0.1,
        np.where(
            phase < 0.50,
            12.4,
            3.3 + 2.2 * np.exp(-6.0 * (phase - 0.50)) * np.sin(2 * np.pi * 6.0 * (phase - 0.50)),
        ),
    )
    vout = np.full_like(t, 12.0)
    w = B.Waves(t, {"v(sw)": vsw, "v(out)": vout})
    measured = fit_boost.switching_freq_boost(w, "sw", "out")
    assert abs(measured - fsw) / fsw < 0.02


def test_bench_overload_clamps_via_ideal_diode_not_short():
    pins = [(1, "VIN"), (2, "SW"), (3, "VOUT"), (4, "GND")]
    ex = B.Example(Path("b.asc"), ["V1 IN 0 5", "L1 IN SWN 10u", "XU1 IN SWN OUT 0 B", ".end"], 2,
                   ["IN", "SWN", "OUT", "0"], pins,
                   {"": {"vin": "IN", "sw": "SWN", "vout": "OUT", "gnd": "0"}})
    ovl = fit_boost.bench_overload(ex, {"vin": 5.0, "vout": 12.0})
    assert ovl is not None
    txt = ovl.text
    assert "Vclone_ovl clone_ovl 0 9" in txt       # max(5 + 0.5, 0.75 * 12) = 9.0 V
    assert "Dclone_ovl OUT clone_ovl clone_dideal" in txt
    assert "Rclone_ovl" not in txt

    # Low boost ratio where Vin + 0.5 > 0.75 * Vout
    ovl2 = fit_boost.bench_overload(ex, {"vin": 3.0, "vout": 4.2})
    assert "Vclone_ovl clone_ovl 0 3.5" in ovl2.text


def test_params_from_low_uvlo_sync_and_rhp_compensation():
    # External diode + VOUT pin (like LT1302) -> sync must be False
    pins = [(1, "VIN"), (2, "SW"), (3, "Sense"), (4, "GND")]
    meas = {
        "base": {
            "vin": 0.9,
            "vout": 3.3,
            "vout_fixed": 3.3,
            "fsw": 1.2e6,
            "l_val": 2.2e-6,
            "cout": 10e-6,
            "il_avg": 0.8,
            "il_max": 1.2,
            "ext_diode": True,
        },
        "overload": {"il_max": 2.5},
    }
    prm = fit_boost.params_from(meas, pins)
    c = prm.channels[""]
    assert c.sync is False
    assert c.fb_div == 1.0 and c.vref == 3.3
    assert prm.vuv_r == pytest.approx(0.7 * 0.9)
    assert c.ilim - c.slope * (1.0 - 0.9 / 3.3) == pytest.approx(2.5)

    # Check RHP-zero-safe fc and Vout/Vin rc scaling
    f_rhp = 0.9 / (2 * math.pi * 2.2e-6 * 0.8)
    expected_fc = min(1.2e6 / 12, f_rhp / 3)
    expected_rc = 2 * math.pi * expected_fc * 10e-6 * 3.3 * (3.3 / 0.9) / (3.3 * c.gm * c.ics)
    assert c.rc == pytest.approx(expected_rc, rel=1e-4)

    # JSON roundtrip
    prm2 = boost.Params.from_json(prm.to_json())
    assert prm2.vuv_r == pytest.approx(prm.vuv_r)
    assert prm2.channels[""].rc == pytest.approx(c.rc)
