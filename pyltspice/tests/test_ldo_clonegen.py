"""Unit tests for the LDO behavioural clone generator (roles, ldo.py, fit_ldo.py)."""
from pathlib import Path

from pyltspice.clonegen import fit_ldo, ldo, roles
from pyltspice.sim.runner import Simulator

ADM7170_PINS = [(1, "Vin"), (2, "Sense"), (3, "EN"), (4, "SS"), (5, "Vout"), (6, "GND")]
LT3060_PINS = [(1, "Ref/Byp"), (2, "ADJ"), (3, "OUT"), (5, "IN"), (7, "_SHDN"), (8, "GND")]
LT3080_PINS = [(2, "SET"), (3, "OUT"), (4, "Vcntrl"), (5, "IN")]
LT3045_PINS = [(1, "IN"), (3, "EN/UV"), (4, "PG"), (5, "ILIM"), (6, "PGFB"),
               (7, "SET"), (8, "GND"), (9, "OUTS"), (10, "OUT")]
LT1964_PINS = [(1, "GND"), (2, "IN"), (3, "_SHDN"), (4, "ADJ"), (5, "OUT"), (6, "BYP")]
LT3094_PINS = [(1, "In"), (3, "En"), (4, "Pg"), (5, "Pgfb"), (6, "Ilim"),
               (7, "Vioc"), (8, "Set"), (9, "Gnd"), (10, "Outs"), (11, "Out")]


def test_ldo_pin_roles_and_buck_compat():
    chans, unk = roles.map_pins(LT3060_PINS)
    assert not unk
    r = chans[""]
    assert r["byp"] == [1] and r["fb"] == [2] and r["vout"] == [3] and r["vin"] == [5] and r["en"] == [7]

    chans, unk = roles.map_pins(LT3080_PINS)
    assert not unk
    r = chans[""]
    assert r["set"] == [2] and r["vout"] == [3] and r["bias"] == [4] and r["vin"] == [5]
    assert "gnd" not in r

    chans, unk = roles.map_pins(LT3045_PINS)
    assert not unk
    r = chans[""]
    assert r["pg"] == [4] and r["ilim"] == [5] and r["pgfb"] == [6] and r["set"] == [7]
    power, sense = ldo.split_vout_sense(LT3045_PINS, r)
    assert power == [10] and sense == [9]

    # Extra LDO roles
    assert roles.role_of("VOUT_SENSE") == ("sense", "")
    assert roles.role_of("OUTPUT") == ("vout", "")
    assert roles.role_of("VADJ") == ("fb", "")
    # Buck compatibility: Sense on LT1374 still maps to vout
    assert roles.role_of("Sense") == ("vout", "")


def test_ldo_subckt_fixed_positive():
    p = ldo.Params(mode="fixed", polarity=1, vref=3.3, ilim=0.6, iss=1e-6, ss_max=1.2)
    text = ldo.subckt("ADM7170_TEST", ADM7170_PINS, p)
    assert text.splitlines()[0] == ".subckt ADM7170_TEST p1 p2 p3 p4 p5 p6"
    assert text.rstrip().endswith(".ends ADM7170_TEST")
    # Kelvin sense pin p2 must NOT be shorted to power output p5
    assert "R_tie2" not in text and "R_tie5" not in text
    assert "B_ss p6 p4" in text
    assert "B_pass p1 p5 I=1*" in text
    assert "B_iq p1 p6" in text


def test_ldo_subckt_adj_negative():
    p = ldo.Params(mode="adj", polarity=-1, vref=1.22, ilim=0.3, tss=1e-3)
    text = ldo.subckt("LT1964_TEST", LT1964_PINS, p)
    assert text.splitlines()[0] == ".subckt LT1964_TEST p1 p2 p3 p4 p5 p6"
    assert "sqrt(V(p3,p1)**2+1e-6)" in text
    assert "B_pass p2 p5 I=-1*" in text
    assert "B_iq p1 p2" in text
    assert "B_ssi 0 u_ssi" in text


def test_ldo_subckt_set_floating():
    p = ldo.Params(mode="set", polarity=1, iset=10e-6, ilim=1.5)
    text = ldo.subckt("LT3080_TEST", LT3080_PINS, p)
    # Gap at order 1 is filled with p1
    assert text.splitlines()[0] == ".subckt LT3080_TEST p1 p2 p3 p4 p5"
    assert "B_set p5 p2 I=1*1e-05*" in text
    assert "B_pass p5 p3 I=1*" in text
    # Floating LDO: no GND pin, so no B_iq or R_gnd
    assert "B_iq" not in text
    assert "R_gnd" not in text


def test_ldo_subckt_set_negative_pgfb():
    p = ldo.Params(mode="set", polarity=-1, iset=100e-6, ilim=0.6, pg_vref=0.3, en_pullup=2.0)
    text = ldo.subckt("LT3094_TEST", LT3094_PINS, p)
    assert "B_set p1 p8 I=-1*0.0001*" in text
    assert "B_pass p1 p11 I=-1*" in text
    assert "B_pg p4 p9" in text
    assert "B_enpu p9 p3" in text


def test_params_from_and_roundtrip():
    meas = {
        "base": {
            "mode": "fixed", "polarity": 1, "vin": 3.8, "vout": 3.3, "vref": 3.3,
            "i_load": 0.33, "tss": 2e-4, "en_pullup": 1.8,
        },
        "ilim": {"ilim": 0.1},       # below i_load -> floor kicks in
        "dropout": {"rpass": 5.0},   # too large for 0.5V headroom -> clamped
        "en": {"ven_r": 1.1, "ven_f": 1.0},
    }
    p = fit_ldo.params_from(meas, ADM7170_PINS)
    assert p.mode == "fixed" and p.polarity == 1 and p.vref == 3.3
    assert p.ilim >= 0.33 * 1.5 - 1e-9
    assert p.vdo0 + 0.33 * p.rpass <= 0.7 * 0.5 + 1e-9
    assert p.ven_r == 1.1 and p.ven_f == 1.0 and p.en_pullup == 1.8
    assert ldo.Params.from_json(p.to_json()) == p


def test_ngspice_ldo_regulation(tmp_path: Path):
    """Smoke-simulate all 3 LDO modes in ngspice to verify convergence and regulation."""
    cases = [
        (
            "ADM7170_SIM", ADM7170_PINS,
            ldo.Params(mode="fixed", polarity=1, vref=3.3, ilim=1.0, tss=50e-6),
            "V1 in 0 5\nXU1 in out in nc_ss out 0 ADM7170_SIM\nRload out 0 10\nCout out 0 4.7u\n.tran 0 1m\n",
            3.3,
        ),
        (
            "LT1964_SIM", LT1964_PINS,
            ldo.Params(mode="adj", polarity=-1, vref=1.22, ilim=0.5, tss=50e-6),
            "V1 in 0 -5\nXU1 0 in in out out nc_byp LT1964_SIM\nRload out 0 100\nCout out 0 1u\n.tran 0 1m\n",
            -1.22,
        ),
        (
            "LT3080_SIM", LT3080_PINS,
            ldo.Params(mode="set", polarity=1, iset=10e-6, ilim=1.5),
            "V1 in 0 4.5\nXU1 nc1 nset out in in LT3080_SIM\nRset nset 0 100k\nRload out 0 2\nCout out 0 2.2u\n.tran 0 200u\n",
            1.0,
        ),
    ]
    for name, pins, prm, body, expected in cases:
        netlist = f"* test {name}\n{ldo.subckt(name, pins, prm)}\n{body}.end\n"
        r = Simulator(netlist, tmp_path / name, [tmp_path]).run()
        assert r.ok, f"{name} ngspice failed: {r.log[-300:]}"
        p = next(pl for pl in r.plots if pl.analysis == "tran")
        vout = p.get("v(out)")
        assert vout is not None
        got = float(vout[-1].real)
        assert abs(got - expected) / abs(expected) < 0.02, f"{name}: got {got}, expected {expected}"
