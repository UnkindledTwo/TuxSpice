"""Tests for KiCad-style 9V DC barrel jacks and 6.3mm (1/4") audio jacks."""
import re

import numpy as np
import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from pyltspice import config
from pyltspice.model import asc
from pyltspice.model.asy import load_asy
from pyltspice.model.library import default_library
from pyltspice.model.netlist import generate_netlist
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet
from pyltspice.ui.schematic_view import SchematicScene
from pyltspice.ui.theme import theme

from .conftest import needs_ngspice

CONNECTORS = {
    "Barrel_Jack": ["TIP", "SLEEVE"],
    "Barrel_Jack_Switch": ["TIP", "SLEEVE", "SW"],
    "DC_Jack_9V_CenterNeg": ["TIP", "SLEEVE", "SW"],
    "DC_Jack_9V_CenterPos": ["TIP", "SLEEVE", "SW"],
    "AudioJack2_6.3mm": ["T", "S"],
    "AudioJack2_6.3mm_Switch": ["T", "TN", "S"],
    "AudioJack3_6.3mm": ["T", "R", "S"],
    "AudioJack3_6.3mm_Switch": ["T", "TN", "R", "RN", "S"],
}


def _parse_subckts(lib_path):
    """Return {subckt_name: [pin_names]} parsed from a SPICE library file."""
    subckts = {}
    for line in lib_path.read_text().splitlines():
        m = re.match(r"^\s*\.subckt\s+(\S+)\s+(.*)$", line, re.IGNORECASE)
        if not m:
            continue
        name = m.group(1)
        rest = re.split(r"\bparams:", m.group(2), flags=re.IGNORECASE)[0]
        pins = [tok for tok in rest.split() if "=" not in tok]
        subckts[name] = pins
    return subckts


def _run(tmp_path, body, analysis, tag):
    lib = config.BUNDLED_MODELS / "tuxspice_connectors.lib"
    net = f"* connector test\n.include \"{lib}\"\n{body}\n{analysis}\n.end\n"
    res = Simulator(net, tmp_path / tag).run()
    assert res.ok, res.errors
    return VectorSet(res.plots[0])


def _op(tmp_path, body, tag):
    vs = _run(tmp_path, body, ".op", tag)
    return lambda name: float(np.real(vs.get(name))[0])


# ---- 1. Symbol & library metadata verification ----

@pytest.mark.parametrize("name,expected_pins", sorted(CONNECTORS.items()))
def test_connector_symbol_metadata_and_grid(name, expected_pins):
    sym_path = config.BUNDLED_SYM / "Connectors" / f"{name}.asy"
    assert sym_path.is_file(), f"Missing symbol {sym_path}"
    sym = load_asy(sym_path)

    assert sym.symbol_type == "CELL"
    assert sym.attrs.get("Prefix") == "X"
    assert sym.attrs.get("SpiceModel") == name
    assert sym.attrs.get("ModelFile") == "tuxspice_connectors.lib"
    assert sym.attrs.get("SpiceLine"), f"{name} should expose default SpiceLine params"
    assert 0 in sym.windows and 3 in sym.windows
    assert len(sym.shapes) > 0

    # Every pin must lie on the 16-unit schematic grid
    for p in sym.pins:
        assert p.x % 16 == 0 and p.y % 16 == 0, f"{name} pin {p.name} at ({p.x}, {p.y}) off 16-unit grid"

    ordered = [p.name for p in sorted(sym.pins, key=lambda p: p.order)]
    assert ordered == expected_pins

    # Cross-check against .subckt in tuxspice_connectors.lib
    subckts = _parse_subckts(config.BUNDLED_MODELS / "tuxspice_connectors.lib")
    assert name in subckts, f".subckt {name} missing from tuxspice_connectors.lib"
    assert len(subckts[name]) == len(expected_pins)

    # Resolvable through default_library
    assert default_library().get(f"Connectors\\{name}") is not None


def test_connectors_lib_ltspice_syntax_compatible():
    """Ensure tuxspice_connectors.lib avoids ngspice-only C ternary / logical ops."""
    lib_text = (config.BUNDLED_MODELS / "tuxspice_connectors.lib").read_text()
    code_lines = [ln for ln in lib_text.splitlines() if ln.strip() and not ln.lstrip().startswith("*")]
    code = "\n".join(code_lines)
    assert "?" not in code, "Use if(cond, a, b) instead of C-style ternary for LTspice compatibility"
    assert "&&" not in code and "||" not in code


# ---- 2. Passive & switched jack continuity / isolation tests ----

@needs_ngspice
@pytest.mark.parametrize(
    "model,node_list,sw_pairs,off_params",
    [
        ("Barrel_Jack_Switch", "tip slv sw", [("slv", "sw")], "V=0"),
        ("AudioJack2_6.3mm_Switch", "t tn s", [("t", "tn")], "VAMP=0"),
        ("AudioJack3_6.3mm_Switch", "t tn r rn s", [("t", "tn"), ("r", "rn")], "VAMP=0 VAMP_R=0"),
    ],
)
def test_switched_jack_continuity_and_isolation(tmp_path, model, node_list, sw_pairs, off_params):
    # PLUGGED=0 -> normalled contacts closed (< 0.1 Ohm)
    for idx, (a, b) in enumerate(sw_pairs):
        ties = "\n".join(
            f"Rtie_{n} {n} 0 1G" for n in node_list.split() if n not in (a, b)
        )
        body_closed = (
            f"XJ1 {node_list} {model} PLUGGED=0\n"
            f"Vtest {a} 0 1\n"
            f"Rload {b} 0 100\n"
            f"{ties}\n"
        )
        v = _op(tmp_path, body_closed, f"{model}_closed_{idx}")
        va, vb = v(f"V({a})"), v(f"V({b})")
        i_load = vb / 100.0
        r_on = (va - vb) / i_load
        assert r_on < 0.1, f"{model} {a}-{b} PLUGGED=0 Ron={r_on:.4f} Ohm (expected < 0.1 Ohm)"

        # PLUGGED=1 (with source disabled so we measure pure switch isolation) -> open (> 1 MOhm)
        body_open = (
            f"XJ1 {node_list} {model} PLUGGED=1 {off_params}\n"
            f"Vtest {a} 0 1\n"
            f"Rload {b} 0 100k\n"
            f"{ties}\n"
        )
        v_open = _op(tmp_path, body_open, f"{model}_open_{idx}")
        vb_open = v_open(f"V({b})")
        assert vb_open < 0.05, f"{model} {a}-{b} PLUGGED=1 leaked vb={vb_open} V"
        r_off = 100e3 * (1.0 - vb_open) / max(vb_open, 1e-18)
        assert r_off > 1e6, f"{model} {a}-{b} PLUGGED=1 Roff={r_off:.1f} Ohm (expected > 1 MOhm)"


@needs_ngspice
@pytest.mark.parametrize(
    "model,node_list,passive_params",
    [
        ("Barrel_Jack", "tip slv", "PLUGGED=0"),
        ("Barrel_Jack", "tip slv", "V=0 PLUGGED=1"),
        ("AudioJack2_6.3mm", "t s", "PLUGGED=0"),
        ("AudioJack2_6.3mm", "t s", "VAMP=0 PLUGGED=1"),
        ("AudioJack3_6.3mm", "t r s", "PLUGGED=0"),
        ("AudioJack3_6.3mm", "t r s", "VAMP=0 VAMP_R=0 PLUGGED=1"),
    ],
)
def test_passive_jacks_isolation(tmp_path, model, node_list, passive_params):
    nodes = node_list.split()
    ties = "\n".join(f"Rtie_{n} {n} 0 100k" for n in nodes[1:])
    body = (
        f"XJ1 {node_list} {model} {passive_params}\n"
        f"Vtest {nodes[0]} 0 5\n"
        f"{ties}\n"
    )
    tag = f"{model}_iso_{passive_params.replace(' ', '_').replace('=', '')}"
    v = _op(tmp_path, body, tag)
    for n in nodes[1:]:
        assert abs(v(f"V({n})")) < 1e-4


# ---- 3. DC barrel jacks: user-defined V, IMAX current limit, DC current I, failover ----

@needs_ngspice
@pytest.mark.parametrize(
    "model,nodes_tpl,v_set,imax_set",
    [
        ("Barrel_Jack", "vcc 0", 12.0, 0.25),
        ("Barrel_Jack_Switch", "vcc 0 sw", 5.0, 0.20),
        ("DC_Jack_9V_CenterPos", "vcc 0 sw", 15.0, 0.30),
        ("DC_Jack_9V_CenterNeg", "0 vcc sw", 12.0, 0.20),
    ],
)
def test_barrel_jacks_user_voltage_and_current_limit(tmp_path, model, nodes_tpl, v_set, imax_set):
    # Light load: regulates to user-defined V (within Rser=50m drop)
    sw_tie = "Rswtie sw 0 1G\n" if "sw" in nodes_tpl else ""
    body_v = (
        f"XJ1 {nodes_tpl} {model} V={v_set} IMAX={imax_set} PLUGGED=1\n"
        f"Rload vcc 0 1k\n"
        f"{sw_tie}"
    )
    vv = _op(tmp_path, body_v, f"{model}_v")
    expected_v = v_set * 1000.0 / 1000.05
    assert abs(vv("V(vcc)") - expected_v) < 0.02

    # Heavy / near-short load (1 Ohm): smooth current limit clamps cleanly at IMAX
    body_ilim = (
        f"XJ1 {nodes_tpl} {model} V={v_set} IMAX={imax_set} PLUGGED=1\n"
        f"Rshort vcc 0 1\n"
        f"{sw_tie}"
    )
    vi = _op(tmp_path, body_ilim, f"{model}_ilim")
    i_out = vi("V(vcc)") / 1.0
    assert abs(i_out - imax_set) < 0.01 * imax_set

    # Pure DC current-source mode: V=0, I=0.15 A into 10 Ohm -> 1.5 V
    body_i = (
        f"XJ1 {nodes_tpl} {model} V=0 I=0.15 PLUGGED=1\n"
        f"Rload vcc 0 10\n"
        f"{sw_tie}"
    )
    vc = _op(tmp_path, body_i, f"{model}_isrc")
    assert abs(vc("V(vcc)") - 1.5) < 1e-3


@needs_ngspice
def test_dc_jack_9v_center_neg_failover(tmp_path):
    """Boss/guitar-pedal style center-negative jack:
    TIP = GND (-), SLEEVE = +V rail, SW = backup battery (+).
    """
    body_plugged = (
        "XJ1 0 vcc sw DC_Jack_9V_CenterNeg V=9 IMAX=1 PLUGGED=1\n"
        "Vbat sw 0 8.4\n"
        "Rload vcc 0 100\n"
    )
    vp = _op(tmp_path, body_plugged, "cneg_plugged")
    assert abs(vp("V(vcc)") - 9.0 * 100.0 / 100.05) < 0.02
    assert abs(vp("I(Vbat)")) < 1e-6

    body_unplugged = (
        "XJ1 0 vcc sw DC_Jack_9V_CenterNeg V=9 IMAX=1 PLUGGED=0\n"
        "Vbat sw 0 8.4\n"
        "Rload vcc 0 100\n"
    )
    vu = _op(tmp_path, body_unplugged, "cneg_unplugged")
    assert abs(vu("V(vcc)") - 8.4 * 100.0 / 100.01) < 0.02
    assert abs(abs(vu("I(Vbat)")) - 8.4 / 100.01) < 1e-3


@needs_ngspice
@pytest.mark.parametrize("model", ["DC_Jack_9V_CenterPos", "Barrel_Jack_Switch"])
def test_dc_jack_center_pos_failover(tmp_path, model):
    """Center-positive switched barrel jack:
    TIP = +V rail, SLEEVE = GND (-), SW = backup battery (-) return.
    """
    body_plugged = (
        f"XJ1 vcc 0 sw {model} V=9 IMAX=1 PLUGGED=1\n"
        "Vbat vcc sw 8.4\n"
        "Rload vcc 0 100\n"
    )
    vp = _op(tmp_path, body_plugged, f"{model}_plugged")
    assert abs(vp("V(vcc)") - 9.0 * 100.0 / 100.05) < 0.02
    assert abs(vp("I(Vbat)")) < 1e-6

    body_unplugged = (
        f"XJ1 vcc 0 sw {model} V=9 IMAX=1 PLUGGED=0\n"
        "Vbat vcc sw 8.4\n"
        "Rload vcc 0 100\n"
    )
    vu = _op(tmp_path, body_unplugged, f"{model}_unplugged")
    assert abs(vu("V(vcc)") - 8.4 * 100.0 / 100.01) < 0.02
    assert abs(abs(vu("I(Vbat)")) - 8.4 / 100.01) < 1e-3


# ---- 4. 6.3mm Audio Jacks: user-defined voltage/current in .op, .ac, .tran ----

@needs_ngspice
@pytest.mark.parametrize(
    "model,nodes_tpl",
    [
        ("AudioJack2_6.3mm", "out 0"),
        ("AudioJack2_6.3mm_Switch", "out tn 0"),
    ],
)
def test_audio_ts_tran_ac_imax_and_current(tmp_path, model, nodes_tpl):
    tn_tie = "Rtn tn 0 1G\n" if "tn" in nodes_tpl else ""

    # 1) .tran: user-defined VAMP=0.4V, FREQ=1kHz, ROUT=10k into Rload=10k -> 0.2V peak sine
    body_tran = (
        f"XJ1 {nodes_tpl} {model} VAMP=0.4 FREQ=1k ROUT=10k IMAX=10m PLUGGED=1\n"
        f"Rload out 0 10k\n"
        f"{tn_tie}"
    )
    vs_tr = _run(tmp_path, body_tran, ".tran 10u 5m", f"{model}_tran")
    t = np.real(vs_tr.x)
    vout = np.real(vs_tr.get("V(out)"))
    # Skip first 1ms, check peak amplitude (~0.2V) and positive zero-crossings (~1kHz)
    mask = t >= 1e-3
    peak = float(np.max(np.abs(vout[mask])))
    assert abs(peak - 0.2) < 0.01, f"{model} expected 0.2V peak, got {peak:.4f}V"
    crossings = np.where((vout[mask][:-1] <= 0) & (vout[mask][1:] > 0))[0]
    assert 3 <= len(crossings) <= 5, f"{model} expected ~4 cycles in 4ms, got {len(crossings)}"

    # 2) .ac: small-signal magnitude = VAMP * Rload / (Rload + ROUT) = 0.4 * 10k / 20k = 0.2V
    vs_ac = _run(tmp_path, body_tran, ".ac dec 5 100 10k", f"{model}_ac")
    mag = np.abs(vs_ac.get("V(out)"))
    assert np.allclose(mag, 0.2, rtol=0.02)

    # 3) IMAX current limit: VAMP=5V, ROUT=100, IMAX=5m into 10 Ohm short -> clamped at 5mA (50mV)
    body_ilim = (
        f"XJ1 {nodes_tpl} {model} VAMP=0 VDC=5 ROUT=100 IMAX=5m PLUGGED=1\n"
        f"Rload out 0 10\n"
        f"{tn_tie}"
    )
    vi = _op(tmp_path, body_ilim, f"{model}_ilim")
    i_out = vi("V(out)") / 10.0
    assert abs(i_out - 5e-3) < 2e-4

    # 4) User-defined current output: IAMP=2m, IDC=1m, VAMP=0 into 1k -> 1V DC + 2V peak AC
    body_cur = (
        f"XJ1 {nodes_tpl} {model} VAMP=0 VDC=0 IAMP=2m IDC=1m FREQ=1k PLUGGED=1\n"
        f"Rload out 0 1k\n"
        f"{tn_tie}"
    )
    vc_op = _op(tmp_path, body_cur, f"{model}_idc")
    assert abs(vc_op("V(out)") - 1.0) < 1e-3
    vs_cur_tr = _run(tmp_path, body_cur, ".tran 10u 4m", f"{model}_iamp")
    vcur = np.real(vs_cur_tr.get("V(out)"))
    assert abs(float(np.max(vcur)) - 3.0) < 0.05
    assert abs(float(np.min(vcur)) - (-1.0)) < 0.05


@needs_ngspice
@pytest.mark.parametrize(
    "model,nodes_tpl",
    [
        ("AudioJack3_6.3mm", "out_l out_r 0"),
        ("AudioJack3_6.3mm_Switch", "out_l tn out_r rn 0"),
    ],
)
def test_audio_trs_independent_stereo_channels(tmp_path, model, nodes_tpl):
    ties = "Rtn tn 0 1G\nRrn rn 0 1G\n" if "tn" in nodes_tpl else ""
    # Left (Tip): 0.6V @ 1kHz, ROUT=1k into 100k (~0.594V peak)
    # Right (Ring): 0.2V @ 2kHz, ROUT_R=1k into 100k (~0.198V peak)
    body = (
        f"XJ1 {nodes_tpl} {model} "
        f"VAMP=0.6 FREQ=1k ROUT=1k VAMP_R=0.2 FREQ_R=2k ROUT_R=1k PLUGGED=1\n"
        f"Rload_l out_l 0 100k\n"
        f"Rload_r out_r 0 100k\n"
        f"{ties}"
    )
    vs = _run(tmp_path, body, ".tran 10u 5m", f"{model}_stereo")
    t = np.real(vs.x)
    vl = np.real(vs.get("V(out_l)"))
    vr = np.real(vs.get("V(out_r)"))
    mask = t >= 1e-3

    peak_l = float(np.max(np.abs(vl[mask])))
    peak_r = float(np.max(np.abs(vr[mask])))
    assert abs(peak_l - 0.6 * 100 / 101) < 0.015
    assert abs(peak_r - 0.2 * 100 / 101) < 0.01

    cross_l = len(np.where((vl[mask][:-1] <= 0) & (vl[mask][1:] > 0))[0])
    cross_r = len(np.where((vr[mask][:-1] <= 0) & (vr[mask][1:] > 0))[0])
    assert 3 <= cross_l <= 5
    assert 7 <= cross_r <= 9


# ---- 5. Schematic netlist roundtrip & offscreen rendering ----

@needs_ngspice
def test_schematic_netlist_and_sim_roundtrip(tmp_path):
    """Place DC_Jack_9V_CenterNeg in a Schematic, netlist it, and run ngspice."""
    sch = asc.Schematic()
    j1 = asc.SymbolInst(
        symbol="Connectors\\DC_Jack_9V_CenterNeg",
        x=0,
        y=0,
        orient="R0",
        attrs={"InstName": "J1"},
    )
    sch.items.append(j1)
    sch.items.append(asc.Flag(64, -32, "0"))
    sch.items.append(asc.Flag(64, 0, "vcc"))
    sch.items.append(asc.Text(0, 128, "Left", 2, "!.op"))
    sch.items.append(asc.Text(0, 160, "Left", 2, "!Rload vcc 0 1k"))

    nl = generate_netlist(sch)
    assert not nl.errors, nl.errors
    assert "tuxspice_connectors.lib" in nl.text
    res = Simulator(nl.text, tmp_path / "sch_rt").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    vcc = float(np.real(vs.get("V(vcc)"))[0])
    assert abs(vcc - 9.0) < 0.01


def test_render_all_connectors_offscreen(qapp, tmp_path):
    sch = asc.Schematic()
    names = list(CONNECTORS.keys())
    for idx, name in enumerate(names):
        col = idx % 4
        row = idx // 4
        inst = asc.SymbolInst(
            symbol=f"Connectors\\{name}",
            x=col * 256,
            y=row * 256,
            orient="R0",
            attrs={"InstName": f"J{idx + 1}"},
        )
        sch.items.append(inst)

    sc = SchematicScene(sch)
    rect = QRectF()
    for it in sc.items():
        rect = rect.united(it.sceneBoundingRect())
    assert rect.width() > 0 and rect.height() > 0
    rect = rect.adjusted(-32, -32, 32, 32)
    w = 1200
    h = max(1, int(w * rect.height() / rect.width()))
    img = QImage(w, h, QImage.Format_ARGB32)
    bg = theme().color("background")
    img.fill(bg)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    sc.render(p, QRectF(0, 0, w, h), rect, Qt.KeepAspectRatio)
    p.end()

    out_png = tmp_path / "connectors.png"
    assert img.save(str(out_png))
    assert out_png.stat().st_size > 2000
