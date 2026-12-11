"""Tests for LTspice compatibility fixes (Part A) and user.* model catalog/lookup (Part B)."""
import time
import numpy as np

from pyltspice.sim import adevices, ltcompat
from pyltspice.sim.runner import RunOptions, Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice


# ------------------------------------------------------------------ Part A: VDMOS / .model parens

def test_vdmos_unbalanced_paren_rewrite():
    lines = [
        ".subckt foo 1 2 3",
        "M1 1 2 3 P",
        ".model P VDMOS(Vto=55m Kp=900m pchan noiseless",
        ".ends foo",
    ]
    out = adevices.rewrite_vdmos(lines)
    model_line = out[2]
    assert "((" not in model_line
    assert model_line.count("(") == 1 and model_line.count(")") == 1
    for k in ("cgdmax=0", "cgdmin=0", "cgs=0", "cjo=0"):
        assert k in model_line.lower()


def test_model_params_unclosed_paren():
    p = adevices._model_params("D(Ron=10 Roff=1Meg")
    assert p["ron"] == "10"
    assert p["roff"] == "1Meg"


def test_fix_expressions_balances_model_parens():
    assert ltcompat.fix_expressions(".model P VDMOS(Vto=55m Kp=900m") == ".model P VDMOS(Vto=55m Kp=900m)"
    assert ltcompat.fix_expressions(".model Q1 NPN BF=100 Cje=.5p)") == ".model Q1 NPN BF=100 Cje=.5p"
    # already balanced stays unchanged
    assert ltcompat.fix_expressions(".model D1 D(Is=1e-14)") == ".model D1 D(Is=1e-14)"


@needs_ngspice
def test_vdmos_unbalanced_paren_simulates(tmp_path):
    nl = (
        "* vdmos unclosed paren\n"
        "V1 d 0 5\n"
        "V2 g 0 2\n"
        "R1 d out 100\n"
        "M1 out g 0 NMOD\n"
        ".model NMOD VDMOS(Vto=1 Kp=1 noiseless\n"
        ".op\n"
    )
    res = Simulator(nl, tmp_path / "vdmos").run()
    assert res.ok, res.errors


# ------------------------------------------------------------------ Part A: G/E table() & table=()

def test_convert_table_forms():
    assert adevices.convert_table("G4 0 N006 5 3 table( 2,0 3,4.2m 10 5.6m)") == \
        "G4 0 N006 TABLE {V(5,3)} = (2,0) (3,4.2m) (10,5.6m)"
    assert adevices.convert_table("G16 0 DI3 DI2 0 table=(.49 -1u, .51 1u)") == \
        "G16 0 DI3 TABLE {V(DI2,0)} = (.49,-1u) (.51,1u)"
    assert adevices.convert_table("E1 out 0 in 0 table=((0,0), (1,2))") == \
        "E1 out 0 TABLE {V(in,0)} = (0,0) (1,2)"


def test_expand_table_calls_preserves_element_table():
    g_line = "G4 0 N006 5 3 table( 2,0 3,4.2m 10 5.6m)"
    assert ltcompat.fix_expressions(g_line) == g_line
    # Behavioral table(x, x1, y1, ...) is still expanded
    b_line = "B1 out 0 V=table(V(in), 0, 0, 1, 2)"
    expanded = ltcompat.fix_expressions(b_line)
    assert "table(" not in expanded.lower()
    assert "?" in expanded


@needs_ngspice
def test_g_table_simulates(tmp_path):
    nl = (
        "* g table\n"
        "V1 in 0 2.5\n"
        "G1 0 out1 in 0 table( 2,0 3,4.2m 10 5.6m)\n"
        "R1 out1 0 1k\n"
        "V2 in2 0 0.5\n"
        "G2 0 out2 in2 0 table=(.49 -1m, .51 1m)\n"
        "R2 out2 0 1k\n"
        ".op\n"
    )
    res = Simulator(nl, tmp_path / "gtab").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    assert abs(vs.get("V(out1)")[0] - 2.1) < 1e-2
    assert abs(vs.get("V(out2)")[0] - 0.0) < 1e-3


# ------------------------------------------------------------------ Part A: Relative PWL timestamps

def test_pwl_relative_timestamps_rewrite():
    nl = (
        "* pwl\n"
        "V1 a 0 PWL(0 5 9m 5 +1n 0 +250u 0 +1n 5)\n"
        "I1 b 0 PWL(0 1 1m 1 +1n 5 8m 5 +1n 1)\n"
        "V2 c 0 PWL(0 0 1m 5)\n"
        "R1 a 0 1k\n"
        "R2 b 0 1k\n"
        "R3 c 0 1k\n"
        ".tran 10m\n"
    )
    tr = ltcompat.translate(nl)
    assert "+1n" not in tr.text
    assert "+250u" not in tr.text
    assert "0.009000001" in tr.text
    assert "0.009250001" in tr.text
    assert "0.009250002" in tr.text
    assert "0.001000001" in tr.text
    assert "0.008000001" in tr.text
    # plain PWL without '+' is untouched
    assert "PWL(0 0 1m 5)" in tr.text


@needs_ngspice
def test_pwl_relative_timestamps_simulates(tmp_path):
    nl = (
        "* pwl sim\n"
        "V1 a 0 PWL(0 0 1m 0 +1u 5 2m 5 +1u 0)\n"
        "R1 a 0 1k\n"
        "I1 0 b PWL(0 0 1m 0 +1u 1m 2m 1m +1u 0)\n"
        "R2 b 0 1k\n"
        ".tran 0 3m 0 10u\n"
    )
    res = Simulator(nl, tmp_path / "pwl").run()
    assert res.ok, res.errors
    assert "non-increasing" not in res.log.lower()
    p = res.main_plot()
    vs = VectorSet(p)
    va = vs.get("V(a)")
    vb = vs.get("V(b)")
    assert np.interp(0.5e-3, p.x, va) < 0.1
    assert np.interp(1.5e-3, p.x, va) > 4.9
    assert np.interp(2.5e-3, p.x, va) < 0.1
    assert np.interp(1.5e-3, p.x, vb) > 0.9


# ------------------------------------------------------------------ Part A: Other mechanical clusters

def test_resistor_tc_list():
    tr = ltcompat.translate("* r\nV1 a 0 1\nR1 a 0 500k tc = 0 -.25u 0 30p\n.op\n")
    assert "tc1=0" in tr.text
    assert "tc2=-.25u" in tr.text
    assert "30p" not in tr.text


@needs_ngspice
def test_series_diodes_n(tmp_path):
    nl = (
        "* series diodes\n"
        "I1 0 a 1m\n"
        "D1 a 0 D n=3\n"
        ".op\n"
    )
    res = Simulator(nl, tmp_path / "sdio").run()
    assert res.ok, res.errors
    v = VectorSet(res.plots[0]).get("V(a)")[0]
    # 3 silicon diodes in series at 1 mA ≈ 1.8 - 2.3 V
    assert 1.5 < v < 2.5


def test_three_terminal_mos_in_subckt():
    lines = [
        ".subckt amp 1 2 3",
        "M1 1 2 3 N",
        "M2 1 2 3 V",
        ".model N NMOS(Vto=1)",
        ".model V VDMOS(Vto=1)",
        ".ends amp",
    ]
    out = adevices.rewrite_three_terminal_mos(lines)
    assert out[1] == "M1 1 2 3 3 N"
    assert out[2] == "M2 1 2 3 V"


def test_dc_dec_sweep_translates():
    tr = ltcompat.translate("* dc\nV1 in 0 1\nR1 in 0 1k\n.dc dec V1 1 10 2\n")
    assert not tr.errors
    assert tr.dc_sweep is not None
    assert tr.dc_sweep.name == "V1"
    assert len(tr.dc_sweep.values) == 3
    assert "\n.op\n" in tr.text


# ------------------------------------------------------------------ Part B: user.* models

def test_model_catalog_includes_user_models(tmp_path):
    (tmp_path / "user.dio").write_text(".model MY_USER_DIO D(Is=1e-12 Rs=0.5 mfg=Acme)\n")
    (tmp_path / "user.bjt").write_text(".model MY_USER_NPN NPN(Bf=250 Is=1e-15)\n")
    (tmp_path / "user.mos").write_text(".model MY_USER_PMOS VDMOS(Vto=-2 Kp=1 pchan)\n")
    (tmp_path / "user.jft").write_text(".model MY_USER_JFET NJF(Beta=1m Vto=-2)\n")

    cat = ltcompat.model_catalog(user_dir=tmp_path)
    by_name = {p["name"]: p for p in cat}

    assert by_name["MY_USER_DIO"]["library"] == "User"
    assert by_name["MY_USER_DIO"]["kind"] == "d"
    assert by_name["MY_USER_DIO"]["params"]["mfg"] == "Acme"

    assert by_name["MY_USER_NPN"]["library"] == "User"
    assert by_name["MY_USER_NPN"]["kind"] == "npn"

    assert by_name["MY_USER_PMOS"]["library"] == "User"
    assert by_name["MY_USER_PMOS"]["kind"] == "vdmos"
    assert by_name["MY_USER_PMOS"]["pchan"] is True

    assert by_name["MY_USER_JFET"]["library"] == "User"
    assert by_name["MY_USER_JFET"]["kind"] == "njf"

    # Without user_dir, user models do not appear
    cat_default = ltcompat.model_catalog()
    assert "MY_USER_DIO" not in {p["name"] for p in cat_default}


def test_model_catalog_user_overrides_bundled_and_invalidates_on_edit(tmp_path):
    # Pick a model that exists in TuxSpice's bundled library (BC107) and override it
    bjt_file = tmp_path / "user.bjt"
    bjt_file.write_text(".model BC107 NPN(Bf=999)\n")
    cat1 = {p["name"]: p for p in ltcompat.model_catalog(user_dir=tmp_path)}
    assert cat1["BC107"]["library"] == "User"
    assert cat1["BC107"]["params"]["bf"] == "999"

    # Edit user.bjt to add a second model; cache must pick it up
    time.sleep(0.01)
    bjt_file.write_text(".model BC107 NPN(Bf=999)\n.model MY_NEW_PNP PNP(Bf=120)\n")
    cat2 = {p["name"]: p for p in ltcompat.model_catalog(user_dir=tmp_path)}
    assert "MY_NEW_PNP" in cat2
    assert cat2["MY_NEW_PNP"]["library"] == "User"
    assert cat2["MY_NEW_PNP"]["kind"] == "pnp"


def test_is_known_model_recognizes_user_models(tmp_path):
    (tmp_path / "user.bjt").write_text(".model CUSTOM_Q NPN(Bf=200)\n")
    (tmp_path / "user.mos").write_text(".model CUSTOM_M VDMOS(Vto=1.5 Kp=2)\n")

    assert ltcompat._is_known_model("CUSTOM_Q", {}, user_dir=tmp_path)
    assert ltcompat._is_known_model("CUSTOM_M", {}, user_dir=tmp_path)
    assert not ltcompat._is_known_model("CUSTOM_Q", {})

    # 3-terminal BJT with an extra trailing parameter: CUSTOM_Q must be recognized as the model
    # (not mistaken for a 4th substrate node)
    tr = ltcompat.translate(
        "* user bjt\nV1 c 0 5\nI1 0 b 10u\nQ1 c b 0 CUSTOM_Q temp=27\n.op\n",
        user_dir=tmp_path,
    )
    assert not tr.errors
    assert ".model CUSTOM_Q NPN(Bf=200)" in tr.text


@needs_ngspice
def test_user_model_simulates(tmp_path):
    (tmp_path / "user.bjt").write_text(".model MY_SIM_NPN NPN(Bf=100 Is=1e-15)\n")
    nl = (
        "* user sim\n"
        "V1 c 0 5\n"
        "I1 0 b 10u\n"
        "Q1 c b 0 MY_SIM_NPN\n"
        ".op\n"
    )
    res = Simulator(nl, tmp_path / "usim", options=RunOptions(user_dir=tmp_path)).run()
    assert res.ok, res.errors
    ic = VectorSet(res.plots[0]).get("Ic(Q1)")[0]
    assert abs(ic - 1e-3) < 5e-5
