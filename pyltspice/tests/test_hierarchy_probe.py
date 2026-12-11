"""Tests for cross-probing inside hierarchical sheets (Issue #4)."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pyltspice.model import asc
from pyltspice.model.netlist import generate_netlist
from pyltspice.model.symgen import write_symbol_for
from pyltspice.sim.runner import RunOptions, Simulator, hierarchical_prefixes, keep_vector
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_lib, needs_ngspice


def _click(view, x, y, button=Qt.LeftButton, mods=Qt.NoModifier):
    p = view.mapFromScene(x, y)
    QTest.mouseMove(view.viewport(), p)
    QTest.mouseClick(view.viewport(), button, mods, p)


def _build_hierarchy(tmp_path: Path, analysis: str = ".tran 1m", with_lib_subckt: bool = True) -> dict:
    """Create a 2-level hierarchical schematic (top -> stage1 -> stage2) in `tmp_path`."""
    # Level 2: stage2.asc — ports P (in), Q (out)
    # R2 (2k): P -> mid2, R3 (2k): mid2 -> Q, R4 (4k): mid2 -> 0
    # res at R0 has pins (x+16, y+16) and (x+16, y+96); at R90 has pins (x-16, y+16) and (x-96, y+16).
    # So R90 at (96, -16) spans (0, 0) to (80, 0).
    s2 = asc.Schematic(items=[
        # R2 horizontal: (0, 0) -> (80, 0) using R90 at (96, -16)
        asc.SymbolInst("res", 96, -16, "R90", {}, {"InstName": "R2", "Value": "2k"}),
        asc.Wire(-64, 0, 0, 0),
        asc.Flag(-64, 0, "P", "In"),
        # mid2 wire from (80, 0) to (160, 0)
        asc.Wire(80, 0, 160, 0),
        asc.Flag(128, 0, "mid2"),
        # R4 vertical from (128, 0) to ground at (128, 128)
        asc.Wire(128, 0, 128, 32),
        asc.SymbolInst("res", 112, 16, "R0", {}, {"InstName": "R4", "Value": "4k"}),
        asc.Wire(128, 112, 128, 128),
        asc.Flag(128, 128, "0"),
        # R3 horizontal: (160, 0) -> (240, 0) using R90 at (256, -16)
        asc.SymbolInst("res", 256, -16, "R90", {}, {"InstName": "R3", "Value": "2k"}),
        asc.Wire(240, 0, 304, 0),
        asc.Flag(304, 0, "Q", "Out"),
    ])
    s2_path = tmp_path / "stage2.asc"
    s2_path.write_text(s2.to_text())
    s2_asy = write_symbol_for(s2_path)

    # Read stage2 symbol pin offsets so we wire it cleanly in stage1
    from pyltspice.model.asy import load_asy
    sym2 = load_asy(s2_asy)
    p2_in = next(p for p in sym2.pins if p.name.upper() == "P")
    p2_out = next(p for p in sym2.pins if p.name.upper() == "Q")

    # Level 1: stage1.asc — ports A (in), B (out)
    # R1 (1k): A -> mid, X2 (stage2): mid -> B
    x2_x, x2_y = 256, 0
    s1 = asc.Schematic(items=[
        asc.SymbolInst("res", 96, -16, "R90", {}, {"InstName": "R1", "Value": "1k"}),
        asc.Wire(-64, 0, 0, 0),
        asc.Flag(-64, 0, "A", "In"),
        # mid wire from R1 right pin (80, 0) to X2 P pin
        asc.Wire(80, 0, x2_x + p2_in.x, 0),
        asc.Wire(x2_x + p2_in.x, 0, x2_x + p2_in.x, x2_y + p2_in.y),
        asc.Flag(128, 0, "mid"),
        asc.SymbolInst("stage2", x2_x, x2_y, "R0", {}, {"InstName": "X2"}),
        asc.Wire(x2_x + p2_out.x, x2_y + p2_out.y, x2_x + p2_out.x + 64, x2_y + p2_out.y),
        asc.Flag(x2_x + p2_out.x + 64, x2_y + p2_out.y, "B", "Out"),
    ])
    s1_path = tmp_path / "stage1.asc"
    s1_path.write_text(s1.to_text())
    s1_asy = write_symbol_for(s1_path)

    sym1 = load_asy(s1_asy)
    p1_in = next(p for p in sym1.pins if p.name.upper() == "A")
    p1_out = next(p for p in sym1.pins if p.name.upper() == "B")

    # Top level: top.asc — V1 (10V) -> in -> X1 (stage1) -> out -> Rload (2k) -> 0
    x1_x, x1_y = 256, 0
    out_x, out_y = x1_x + p1_out.x + 64, x1_y + p1_out.y
    top_items = [
        # voltage source at (0, 0): pin1 (0, 16), pin2 (0, 96)
        asc.SymbolInst("voltage", 0, 0, "R0", {}, {"InstName": "V1", "Value": "10"}),
        asc.Flag(0, 96, "0"),
        asc.Wire(0, 16, 0, x1_y + p1_in.y),
        asc.Wire(0, x1_y + p1_in.y, x1_x + p1_in.x, x1_y + p1_in.y),
        asc.Flag(64, x1_y + p1_in.y, "in"),
        asc.SymbolInst("stage1", x1_x, x1_y, "R0", {}, {"InstName": "X1"}),
        asc.Wire(x1_x + p1_out.x, x1_y + p1_out.y, out_x, out_y),
        asc.Flag(out_x, out_y, "out"),
        asc.SymbolInst("res", out_x - 16, out_y - 16, "R0", {}, {"InstName": "Rload", "Value": "2k"}),
        asc.Flag(out_x, out_y + 80, "0"),
        asc.Text(0, 160, "Left", 2, f"!{analysis}"),
    ]
    if with_lib_subckt:
        # Inline non-hierarchical macro-model subcircuit (no hidden_lib.asc!)
        top_items.append(asc.Text(
            0, 208, "Left", 2,
            "!.subckt hidden_lib p1 p2\\nRint1 p1 n_int 10k\\nRint2 n_int p2 10k\\n.ends hidden_lib\\n"
            "XLIB in out hidden_lib",
        ))
    top = asc.Schematic(items=top_items)
    top_path = tmp_path / "top.asc"
    top_path.write_text(top.to_text())
    return {"top": top_path, "stage1": s1_path, "stage2": s2_path}


@needs_lib
@needs_ngspice
def test_hierarchical_vectors_saved_with_default_save_options(tmp_path):
    """Hierarchical sheet vectors (1-level and 2-level) are always preserved even when
    Save Defaults hides normal subcircuit voltages and currents."""
    paths = _build_hierarchy(tmp_path, analysis=".tran 1m", with_lib_subckt=True)
    sch = asc.load_asc(paths["top"])
    nl = generate_netlist(sch)
    assert not nl.errors, nl.errors

    # Verify hierarchical_prefixes finds both levels and excludes the non-hierarchical XLIB
    prefs = hierarchical_prefixes(nl.text, [tmp_path])
    assert prefs == frozenset({"x1", "x1.x2"})

    opts = RunOptions()  # default: save_subckt_voltages=False, save_subckt_currents=False
    assert not opts.save_subckt_voltages and not opts.save_subckt_currents
    assert keep_vector("v(x1.mid)", opts, prefs)
    assert keep_vector("v(x1.x2.mid2)", opts, prefs)
    assert keep_vector("i(@r.x1.r1[i])", opts, prefs)
    assert keep_vector("i(@r.x1.x2.r2[i])", opts, prefs)
    assert not keep_vector("v(xlib.n_int)", opts, prefs)
    assert not keep_vector("i(@r.xlib.rint1[i])", opts, prefs)

    res = Simulator(nl.text, tmp_path / "top", [tmp_path], options=opts).run()
    assert res.ok, res.errors
    vs = VectorSet(res.main_plot())
    names = {n.lower() for n in vs.names()}

    # Top-level vectors present
    assert "v(in)" in names and "v(out)" in names and "i(rload)" in names
    # Level 1 hierarchical vectors preserved
    assert "v(x1:mid)" in names
    assert "i(r:x1:r1)" in names
    # Level 2 hierarchical vectors preserved
    assert "v(x1:x2:mid2)" in names
    assert "i(r:x1:x2:r2)" in names
    assert "i(r:x1:x2:r3)" in names
    assert "i(r:x1:x2:r4)" in names
    # Non-hierarchical subckt internals still hidden by Save Defaults
    assert not any("xlib" in n for n in names)


@needs_lib
@needs_ngspice
def test_gui_descend_and_cross_probe_two_levels(qapp, tmp_path):
    """Descend top -> stage1 (X1) -> stage2 (X1:X2), cross-probe wires, ports, resistors,
    and power into the parent's PlotWindow, and verify parent re-run updates children."""
    from pyltspice.ui.main_window import MainWindow

    paths = _build_hierarchy(tmp_path, analysis=".tran 1m", with_lib_subckt=False)
    win = MainWindow()
    win.resize(1200, 800)
    win.show()
    win.open_file(paths["top"])
    top_sw = win.schematic()
    assert top_sw is not None

    win.run_simulation(target=top_sw, interactive=False)
    while win.sim_thread is not None:
        qapp.processEvents()
    qapp.processEvents()

    pw = win.plot_window(top_sw)
    assert pw is not None and top_sw.sim_plot is not None
    orig_plot = top_sw.sim_plot

    # Descend from top -> stage1 (X1)
    x1_inst = next(s for s in top_sw.doc.sch.symbols if s.name == "X1")
    top_sw.descend(x1_inst)
    qapp.processEvents()

    s1_sw = win.schematic()
    assert s1_sw is not None and s1_sw.doc.path.resolve() == paths["stage1"].resolve()
    assert s1_sw.hier_root is top_sw
    assert s1_sw.hier_path == ("X1",)
    assert "(X1)" in s1_sw.title
    assert s1_sw.sim_plot is orig_plot
    assert s1_sw.probe_active()

    # Hover hint on internal wire mid and resistor R1 reports prefixed names + DC operating point
    mid_wire = next(w for w in s1_sw.doc.sch.wires if w.y1 == 0 and w.x1 == 80)
    r1_inst = next(s for s in s1_sw.doc.sch.symbols if s.name == "R1")
    hint_v = s1_sw.probe_hint(mid_wire)
    assert "V(X1:MID)" in hint_v.upper() and "DC operating point" in hint_v
    hint_i = s1_sw.probe_hint(r1_inst)
    assert "I(R:X1:R1)" in hint_i.upper() and "DC operating point" in hint_i

    # Prepare view for clicking in stage1
    s1_sw.view.resetTransform()
    s1_sw.view.centerOn(64, 0)
    qapp.processEvents()

    # Click internal wire mid -> plots V(x1:mid) in parent's PlotWindow
    _click(s1_sw.view, 100, 0)
    # Click port wire A -> resolves to parent net V(in)
    _click(s1_sw.view, -32, 0)
    # Click resistor R1 -> plots I(R:X1:R1)
    _click(s1_sw.view, 40, 0)
    # Alt-click resistor R1 -> plots power V(in,x1:mid)*I(R:X1:R1) (or V(x1:mid,in)*I(R:X1:R1))
    _click(s1_sw.view, 40, 0, mods=Qt.AltModifier)
    qapp.processEvents()

    traces = {t.lower() for t in pw.viewer.trace_names()}
    assert "v(x1:mid)" in traces
    assert "v(in)" in traces
    assert "i(r:x1:r1)" in traces
    assert any("*i(r:x1:r1)" in t and "x1:mid" in t and "in" in t for t in traces)

    # Descend further from stage1 -> stage2 (X1:X2)
    x2_inst = next(s for s in s1_sw.doc.sch.symbols if s.name == "X2")
    s1_sw.descend(x2_inst)
    qapp.processEvents()

    s2_sw = win.schematic()
    assert s2_sw is not None and s2_sw.doc.path.resolve() == paths["stage2"].resolve()
    assert s2_sw.hier_root is top_sw
    assert s2_sw.hier_path == ("X1", "X2")
    assert "(X1:X2)" in s2_sw.title
    assert s2_sw.sim_plot is orig_plot

    s2_sw.view.resetTransform()
    s2_sw.view.centerOn(80, 0)
    qapp.processEvents()

    # Click internal wire mid2 -> plots V(x1:x2:mid2)
    _click(s2_sw.view, 112, 0)
    # Click resistor R2 -> plots I(R:X1:X2:R2)
    _click(s2_sw.view, 40, 0)
    # Verify port P resolves to x1:mid and port Q resolves to out
    assert s2_sw.resolve_net("P") == "x1:mid"
    assert s2_sw.resolve_net("Q") == "out"
    qapp.processEvents()

    traces = {t.lower() for t in pw.viewer.trace_names()}
    assert "v(x1:x2:mid2)" in traces
    assert "i(r:x1:x2:r2)" in traces

    # Re-run simulation on top while children are open -> children receive new sim_plot
    win.run_simulation(target=top_sw, interactive=False)
    while win.sim_thread is not None:
        qapp.processEvents()
    qapp.processEvents()

    assert top_sw.sim_plot is not orig_plot
    assert s1_sw.sim_plot is top_sw.sim_plot
    assert s2_sw.sim_plot is top_sw.sim_plot

    # Standalone saving path is unaffected by hierarchy title suffix
    assert s1_sw.doc.path.name == "stage1.asc"
    assert s2_sw.doc.path.name == "stage2.asc"

    for w in (top_sw, s1_sw, s2_sw):
        w.doc.undo.setClean()
    win.close()


@needs_lib
@needs_ngspice
def test_gui_op_values_in_child_sheet(qapp, tmp_path):
    """After a .op run on the parent, descending into a child sheet populates .op values
    for both prefixed expressions and local net hover."""
    from pyltspice.ui.main_window import MainWindow

    paths = _build_hierarchy(tmp_path, analysis=".op", with_lib_subckt=False)
    win = MainWindow()
    win.open_file(paths["top"])
    top_sw = win.schematic()

    win.run_simulation(target=top_sw, interactive=False)
    while win.sim_thread is not None:
        qapp.processEvents()
    qapp.processEvents()

    x1_inst = next(s for s in top_sw.doc.sch.symbols if s.name == "X1")
    top_sw.descend(x1_inst)
    qapp.processEvents()

    s1_sw = win.schematic()
    assert "v(x1:mid)" in s1_sw.doc.scene.op_values
    assert "v(mid)" in s1_sw.doc.scene.op_values
    assert abs(s1_sw.doc.scene.op_values["v(mid)"] - s1_sw.doc.scene.op_values["v(x1:mid)"]) < 1e-9
    assert 0.0 < s1_sw.doc.scene.op_values["v(mid)"] < 10.0

    for w in (top_sw, s1_sw):
        w.doc.undo.setClean()
    for w in qapp.topLevelWidgets():
        if w is not win and w.isVisible():
            w.close()
    win.close()
