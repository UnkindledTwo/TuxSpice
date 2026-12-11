"""Verification suite for TuxSpice 3PDT footswitches, DPDT, and SPDT switches."""
import re

import numpy as np
import pytest

from pyltspice import config
from pyltspice.model import asc
from pyltspice.model.asy import load_asy
from pyltspice.model.library import default_library
from pyltspice.model.netlist import generate_netlist
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice


EXPECTED_SYMS = {
    "SPDT_Switch":          ["COM", "A", "B"],
    "DPDT_Switch":          ["COM1", "A1", "B1", "COM2", "A2", "B2"],
    "3PDT_Footswitch":      ["COM1", "A1", "B1", "COM2", "A2", "B2", "COM3", "A3", "B3"],
    "3PDT_Footswitch_3x3":  ["1", "2", "3", "4", "5", "6", "7", "8", "9"],
    "3PDT_Footswitch_Ctrl": ["COM1", "A1", "B1", "COM2", "A2", "B2", "COM3", "A3", "B3", "CTRL"],
}


def _subckt_ports(lib_path):
    """Parse .subckt header -> list of port names (excluding params: ...)."""
    ports = {}
    for line in lib_path.read_text().splitlines():
        m = re.match(r"^\s*\.subckt\s+(\S+)\s+(.*)$", line, re.IGNORECASE)
        if not m:
            continue
        name = m.group(1)
        rest = re.split(r"\bparams:", m.group(2), maxsplit=1, flags=re.IGNORECASE)[0]
        ports[name] = rest.split()
    return ports


def _run(tmp_path, netlist, tag):
    if ".lib " not in netlist:
        netlist = netlist.replace(".end", ".lib tuxspice_switches.lib\n.end", 1)
    res = Simulator(netlist, tmp_path / tag).run()
    assert res.ok, res.errors
    return res


# ---- 1. Symbol metadata, 16-unit pin grid, and .subckt port matching ----

@pytest.mark.parametrize("name,expected_pins", sorted(EXPECTED_SYMS.items()))
def test_symbol_metadata_grid_and_subckt_match(name, expected_pins):
    asy_path = config.BUNDLED_SYM / "Switches" / f"{name}.asy"
    assert asy_path.is_file(), f"Missing symbol {asy_path}"
    sym = load_asy(asy_path)

    assert sym.symbol_type == "CELL"
    assert sym.attrs["Value"] == name
    assert sym.attrs["SpiceModel"] == name
    assert sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_switches.lib"
    assert sym.attrs.get("Description", "").strip(), f"{name} missing Description"
    assert 0 in sym.windows and 3 in sym.windows

    ordered = [p.name for p in sorted(sym.pins, key=lambda p: p.order)]
    assert ordered == expected_pins
    assert [p.order for p in sorted(sym.pins, key=lambda p: p.order)] == list(range(1, len(expected_pins) + 1))

    for p in sym.pins:
        assert p.x % 16 == 0 and p.y % 16 == 0, f"{name}.{p.name} off 16-grid: ({p.x}, {p.y})"

    # Pin count matches .subckt definition in tuxspice_switches.lib
    lib_ports = _subckt_ports(config.BUNDLED_MODELS / "tuxspice_switches.lib")
    assert name in lib_ports, f"{name} missing from tuxspice_switches.lib"
    assert len(lib_ports[name]) == len(sym.pins)

    # Discoverable in default symbol library
    assert default_library().get(f"Switches\\{name}") is not None


def test_schematic_netlist_generation():
    """Verify a schematic containing a 3PDT_Footswitch netlists with tuxspice_switches.lib."""
    sch = asc.Schematic()
    inst = asc.SymbolInst(symbol="Switches\\3PDT_Footswitch", x=0, y=0, orient="R0",
                          attrs={"InstName": "SW1"})
    sch.items.append(inst)
    nl = generate_netlist(sch, default_library())
    assert not nl.errors, nl.errors
    assert "tuxspice_switches.lib" in nl.includes
    assert "3PDT_Footswitch" in nl.text
    assert "STATE=0" in nl.text


# ---- 2. Guitar-pedal true-bypass + LED indicator (3PDT_Footswitch & 3PDT_Footswitch_3x3) ----

def _pedal_netlist(part, state):
    """Realistic guitar pedal true-bypass + LED circuit.
    - Guitar source: 0.5V peak @ 1kHz with 10k source impedance
    - Effect block: 3x clean boost (1Meg input Z, 1k output Z)
    - Load: 100k amp input
    - LED indicator: 9V -> 2.2k -> LED -> switched to GND when engaged
    """
    if part == "3PDT_Footswitch":
        # Pins: COM1 A1 B1 COM2 A2 B2 COM3 A3 B3
        sw_line = f"Xsw in_j byp fx_in out_j byp fx_ret led_k nc_led 0 3PDT_Footswitch STATE={state}"
    else:
        # 3PDT_Footswitch_3x3 pins: 1 2 3 4 5 6 7 8 9
        # Col1 (1,2,3; com=2): 2=in_j, 1=byp, 3=fx_in
        # Col2 (4,5,6; com=5): 5=out_j, 4=byp, 6=fx_ret
        # Col3 (7,8,9; com=8): 8=led_k, 7=nc_led, 9=0
        sw_line = f"Xsw byp in_j fx_in byp out_j fx_ret nc_led led_k 0 3PDT_Footswitch_3x3 STATE={state}"

    return f"""* True-bypass guitar pedal test ({part}, STATE={state})
Vin in 0 DC 0 AC 1 SIN(0 0.5 1k)
Rsrc in in_j 10k
Rout out_j 0 100k

* Effect circuit: 3x boost
Rfx_in fx_in 0 1Meg
Efx fx_drv 0 fx_in 0 3.0
Rfx_out fx_drv fx_ret 1k

* 9V LED indicator
V9v vcc 0 9
Rled vcc led_a 2.2k
Dled led_a led_k DLED
.model DLED D(Is=1e-18 N=1.8 Rs=5)

{sw_line}
.ac dec 5 100 10k
.end
"""


@needs_ngspice
@pytest.mark.parametrize("part", ["3PDT_Footswitch", "3PDT_Footswitch_3x3"])
def test_guitar_pedal_true_bypass_and_led(tmp_path, part):
    # STATE=0: Bypass -> input goes straight to output (~0.909x), LED is OFF
    res_byp = _run(tmp_path, _pedal_netlist(part, 0), f"{part}_byp")
    vs_byp = VectorSet(res_byp.plots[0])
    gain_byp = float(np.abs(vs_byp.get("v(out_j)")[len(vs_byp.get("v(out_j)")) // 2]))
    assert 0.89 < gain_byp < 0.92, f"{part} bypass gain={gain_byp}"

    # Check DC operating point for LED current in bypass
    op_byp = _run(tmp_path, _pedal_netlist(part, 0).replace(".ac dec 5 100 10k", ".op"), f"{part}_byp_op")
    vs_bop = VectorSet(op_byp.plots[0])
    iled_byp = abs(float(np.real(vs_bop.get("i(v9v)")[0])))
    assert iled_byp < 1e-6, f"{part} LED should be off in bypass, I={iled_byp}"

    # STATE=1: Engaged -> signal goes through 3x effect (~2.94x), LED is ON (~3.2 mA)
    res_eng = _run(tmp_path, _pedal_netlist(part, 1), f"{part}_eng")
    vs_eng = VectorSet(res_eng.plots[0])
    gain_eng = float(np.abs(vs_eng.get("v(out_j)")[len(vs_eng.get("v(out_j)")) // 2]))
    assert 2.85 < gain_eng < 3.00, f"{part} engaged gain={gain_eng}"

    op_eng = _run(tmp_path, _pedal_netlist(part, 1).replace(".ac dec 5 100 10k", ".op"), f"{part}_eng_op")
    vs_eop = VectorSet(op_eng.plots[0])
    iled_eng = abs(float(np.real(vs_eop.get("i(v9v)")[0])))
    assert 2.5e-3 < iled_eng < 4.0e-3, f"{part} LED should be on when engaged, I={iled_eng}"


@needs_ngspice
def test_3pdt_step_param(tmp_path):
    """Verify .step param STATE list 0 1 works cleanly with 3PDT_Footswitch."""
    net = """* Step STATE test
Vin in 0 5
R1 in com1 1k
Ra a1 0 1k
Rb b1 0 1k
Xsw com1 a1 b1 nc2 a2 b2 nc3 a3 b3 3PDT_Footswitch STATE={sw}
Rnc2 nc2 0 1Meg
Rnc3 nc3 0 1Meg
.step param sw list 0 1
.op
.end
"""
    res = _run(tmp_path, net, "step_3pdt")
    plot = res.plots[0]
    assert len(plot.step_bounds) == 2
    vs = VectorSet(plot)
    va = np.real(vs.get("v(a1)"))
    vb = np.real(vs.get("v(b1)"))
    assert float(va[0]) > 2.45
    assert float(vb[0]) < 1e-4
    assert float(va[1]) < 1e-4
    assert float(vb[1]) > 2.45


# ---- 3. Voltage-controlled 3PDT_Footswitch_Ctrl mid-.tran toggle ----

@needs_ngspice
def test_3pdt_ctrl_mid_transient_toggle(tmp_path):
    net = """* Mid-transient stomp toggle test
Vin in 0 SIN(0 0.5 1k)
Rsrc in in_j 10k
Rout out_j 0 100k

* Effect circuit: 3x boost
Rfx_in fx_in 0 1Meg
Efx fx_drv 0 fx_in 0 3.0
Rfx_out fx_drv fx_ret 1k

* 9V LED indicator
V9v vcc 0 9
Rled vcc led_a 2.2k
Dled led_a led_k DLED
.model DLED D(Is=1e-18 N=1.8 Rs=5)

* Toggle footswitch at t = 5 ms (0V -> 1V with 200us rise)
Vctrl ctrl 0 PULSE(0 1 5m 200u 200u 20m 40m)
Xsw in_j byp fx_in out_j byp fx_ret led_k nc_led 0 ctrl 3PDT_Footswitch_Ctrl

.tran 20u 10m
.end
"""
    res = _run(tmp_path, net, "ctrl_tran")
    vs = VectorSet(res.plots[0])
    t = np.real(vs.x)
    vout = np.real(vs.get("v(out_j)"))
    iled = -np.real(vs.get("i(v9v)"))

    assert np.all(np.isfinite(vout))
    assert np.all(np.isfinite(iled))

    # Bypass window: 1 ms .. 4 ms
    m_byp = (t >= 1e-3) & (t <= 4e-3)
    pk_byp = float(np.max(np.abs(vout[m_byp])))
    i_byp = float(np.mean(iled[m_byp]))
    assert 0.43 < pk_byp < 0.47, f"bypass peak={pk_byp}"
    assert abs(i_byp) < 1e-5, f"bypass LED current={i_byp}"

    # Engaged window: 6 ms .. 9.5 ms
    m_eng = (t >= 6e-3) & (t <= 9.5e-3)
    pk_eng = float(np.max(np.abs(vout[m_eng])))
    i_eng = float(np.mean(iled[m_eng]))
    assert 1.40 < pk_eng < 1.52, f"engaged peak={pk_eng}"
    assert 2.5e-3 < i_eng < 4.0e-3, f"engaged LED current={i_eng}"


# ---- 4. DPDT_Switch & SPDT_Switch in both states ----

@needs_ngspice
@pytest.mark.parametrize("state", [0, 1])
def test_spdt_switch_both_states(tmp_path, state):
    net = f"""* SPDT state={state}
V1 com 0 10
Ra a 0 1k
Rb b 0 1k
Xsw com a b SPDT_Switch STATE={state} Ron=10m Roff=100Meg
.op
.end
"""
    vs = VectorSet(_run(tmp_path, net, f"spdt_{state}").plots[0])
    va = float(np.real(vs.get("v(a)")[0]))
    vb = float(np.real(vs.get("v(b)")[0]))
    if state == 0:
        assert va > 9.999
        assert vb < 1e-3
    else:
        assert va < 1e-3
        assert vb > 9.999


@needs_ngspice
@pytest.mark.parametrize("state", [0, 1])
def test_dpdt_switch_both_states(tmp_path, state):
    net = f"""* DPDT polarity-reversing / dual-channel test state={state}
V1 com1 0 5
V2 com2 0 12
Ra1 a1 0 1k
Rb1 b1 0 1k
Ra2 a2 0 1k
Rb2 b2 0 1k
Xsw com1 a1 b1 com2 a2 b2 DPDT_Switch STATE={state}
.op
.end
"""
    vs = VectorSet(_run(tmp_path, net, f"dpdt_{state}").plots[0])
    va1, vb1 = float(np.real(vs.get("v(a1)")[0])), float(np.real(vs.get("v(b1)")[0]))
    va2, vb2 = float(np.real(vs.get("v(a2)")[0])), float(np.real(vs.get("v(b2)")[0]))
    if state == 0:
        assert va1 > 4.999 and vb1 < 1e-3
        assert va2 > 11.999 and vb2 < 1e-3
    else:
        assert va1 < 1e-3 and vb1 > 4.999
        assert va2 < 1e-3 and vb2 > 11.999


# ---- 5. Offscreen Qt rendering of all 5 symbols ----

@pytest.mark.parametrize("name", sorted(EXPECTED_SYMS))
def test_render_symbol_offscreen(qapp, name):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QGraphicsScene

    from pyltspice.ui.items import SymbolItem

    sym = load_asy(config.BUNDLED_SYM / "Switches" / f"{name}.asy")
    inst = asc.SymbolInst(symbol=f"Switches\\{name}", x=0, y=0, orient="R0",
                          attrs={"InstName": "SW1"})
    item = SymbolItem(inst, sym)
    scene = QGraphicsScene()
    scene.addItem(item)

    rect = item.boundingRect().adjusted(-20, -20, 20, 20)
    assert rect.width() > 20 and rect.height() > 20

    img = QImage(320, 320, QImage.Format_ARGB32)
    img.fill(Qt.white)
    painter = QPainter(img)
    try:
        scene.render(painter, QRectF(img.rect()), rect)
    finally:
        painter.end()

    # Verify non-blank rendering (at least some pixels differ from white background)
    bits = img.bits().tobytes()
    arr = np.frombuffer(bits, dtype=np.uint8).reshape(320, 320, 4)
    non_white = np.any(arr[:, :, :3] != 255, axis=2)
    assert int(np.sum(non_white)) > 100, f"{name} rendered blank"
