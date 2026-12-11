"""Clone generator pieces that don't need LTspice: pin roles, template ports, startup ramps."""
from pyltspice.clonegen import buck, fit, roles
from pyltspice.sim.ltcompat import startup_ramps, translate

LT8640_PINS = [(1, "BIAS"), (2, "INTVCC"), (3, "BST"), (4, "VIN1"), (5, "VIN2"), (6, "GND1"),
               (7, "EN/UV"), (8, "SW"), (9, "RT"), (10, "GND2"), (11, "TR/SS"), (12, "SYNC/MODE"),
               (13, "PG"), (14, "FB"), (15, "GND")]


def test_pin_roles_and_channels():
    chans, unknown = roles.map_pins(LT8640_PINS)
    r = chans[""]
    assert r["vin"] == [4, 5] and r["gnd"] == [6, 10, 15] and r["sw"] == [8]
    assert r["en"] == [7] and r["ss"] == [11] and r["rt"] == [9] and r["bias"] == [1]
    assert not unknown
    dual = [(1, "SW1"), (2, "SW2"), (3, "FB1"), (4, "FB2"), (5, "VIN"), (6, "GND"), (7, "RUN2")]
    assert roles.channels(dual) == ["1", "2"]
    assert roles.map_pins(dual)[0]["2"]["en"] == [7]


def test_buck_subckt_ports_follow_spice_order():
    pins = [(1, "VIN"), (2, "SW"), (3, "FB"), (5, "GND")]      # order 4 is a gap
    text = buck.subckt("X", pins, buck.Params(channels={"": buck.Channel()}))
    assert text.splitlines()[0] == ".subckt X p1 p2 p3 p4 p5"
    assert text.rstrip().endswith(".ends X")


def test_startup_ramps_only_top_level_dc_sources():
    out = startup_ramps(["V1 IN 0 24", "I1 a 0 DC 1m", "V2 b 0 PULSE(0 1 0 1n 1n 1u 2u)",
                         ".subckt s a b", "V3 a b 5", ".ends s"])
    assert out[0] == "V1 IN 0 PWL(0 0 20u 24)"
    assert out[1] == "I1 a 0 PWL(0 0 20u 0.001)"
    assert out[2].startswith("V2 b 0 PULSE") and out[4] == "V3 a b 5"


def test_buck_rt_and_ss_when_unused():
    pins = [(1, "VIN"), (2, "SW"), (3, "FB"), (4, "FREQ"), (5, "TRK"), (6, "GND")]
    c = buck.Channel(rt_k=0.0, iss=0.0, tss=1e-3)
    text = buck.subckt("ADP_TEST", pins, buck.Params(channels={"": c}))
    assert "V_rt" not in text and "B_rt" not in text
    assert "Bc0ssi" in text and "Bc0ss " not in text


def test_params_from_overload_floor_and_sync():
    pins = [(1, "VIN"), (2, "SW"), (3, "FB"), (4, "TRK"), (5, "GND")]
    meas = {
        "base": {"vref": 1.0, "fsw": 1e6, "il_max": 3.0, "diode": True, "ext_diode": False},
        "overload": {"il_max": 1e-8},
    }
    prm = fit.params_from(meas, pins)
    c = prm.channels[""]
    assert c.sync is True
    assert c.ilim >= 3.0 * 1.5 - 1e-9
    assert c.iss == 0.0


def test_softstart_directive_stripped():
    tr = translate("* test\nV1 in 0 5\nR1 in 0 1k\n.softstart 1m\n.tran 1m\n.end\n")
    assert ".softstart" not in tr.text.lower()
    assert not tr.errors
    assert any(".softstart" in w for w in tr.warnings)


def test_buck_en_pullup_emission():
    pins = [(1, "VIN"), (2, "SW"), (3, "FB"), (4, "_SHDN"), (5, "GND")]
    prm = fit.params_from({"base": {"vref": 1.2, "fsw": 500e3, "en_pullup": 2.38}}, pins)
    assert prm.channels[""].en_pullup == 2.38
    text = buck.subckt("LT1374_TEST", pins, prm)
    assert "Bc0enpu p5 p4 I=(min(2.38,max(V(p1,p5),0))-V(p4,p5))/1e6" in text
    text_no_pu = buck.subckt("LT1374_NOPU", pins, buck.Params(channels={"": buck.Channel()}))
    assert "Bc0enpu" not in text_no_pu


def test_umodule_l_int_and_r_fb_top_without_sw_pin():
    pins = [(1, "VIN"), (2, "VOUT"), (3, "VOSET"), (4, "GND")]
    chans, unknown = roles.map_pins(pins)
    assert not unknown and chans[""]["fb"] == [3]
    meas = {
        "base": {
            "is_umod": True,
            "vin": 12.0,
            "vout": 1.5,
            "vref": 0.6,
            "fsw": 800e3,
            "il_avg": 10.0,
            "il_max": 11.5,
            "r_fb_top": 60.4e3,
        }
    }
    prm = fit.params_from(meas, pins)
    c = prm.channels[""]
    assert 0.1e-6 <= c.l_int <= 100e-6
    assert c.r_fb_top == 60.4e3
    assert c.ron_hs <= 0.05 and c.ron_ls <= 0.05
    text = buck.subckt("LTM_NOSW", pins, prm)
    assert "Bc0hs p1 c0sw " in text
    assert "Lc0int c0sw c0lm " in text
    assert "Rc0dcr c0lm p2 10m" in text
    assert "Rc0fbt p2 p3 60400" in text


def test_umodule_l_int_with_sw_pin_and_no_r_fb_top():
    pins = [(1, "VIN"), (2, "LX"), (3, "OUT"), (4, "FB"), (5, "GND")]
    c = buck.Channel(l_int=4.7e-6, r_fb_top=0.0)
    text = buck.subckt("MAXM_TEST", pins, buck.Params(channels={"": c}))
    assert "Bc0hs p1 p2 " in text
    assert "Lc0int p2 c0lm 4.7e-06" in text
    assert "Rc0dcr c0lm p3 10m" in text
    assert "Rc0fbt" not in text


def test_switching_freq_iv_pulses_and_ripple():
    import numpy as np
    from pyltspice.clonegen import bench as B

    t = np.linspace(0, 100e-6, 10001)
    # 500 kHz input current pulses (negative because V source supplies current)
    phase = (t * 500e3) % 1.0
    i_v1 = np.where(phase < 0.25, -2.0, -0.01)
    w = B.Waves(t=t, sig={"i(v1)": i_v1})
    f = B.switching_freq_iv(w, "V1")
    assert abs(f - 500e3) / 500e3 < 0.02

    # Fallback to V(out) ripple when I(V1) is flat
    v_out = 3.3 + 0.02 * np.sin(2 * np.pi * 400e3 * t)
    w2 = B.Waves(t=t, sig={"i(v1)": np.full_like(t, -1.0), "v(out)": v_out})
    f2 = B.switching_freq_iv(w2, "V1", vout="out")
    assert abs(f2 - 400e3) / 400e3 < 0.02
