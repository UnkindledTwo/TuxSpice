"""Tests for the self-contained Symbol Editor (`ui/symbol_window.py`)."""
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter

from pyltspice import config
from pyltspice.model import asc, asy
from pyltspice.model.geometry import GRID
from pyltspice.ui.symbol_window import (
    SymbolWindow,
    WindowRef,
    create_symbol_from_schematic,
    format_asy,
    pins_from_schematic,
    write_asy,
)

from .conftest import needs_lib

BUNDLED_LM224 = Path(__file__).resolve().parents[1] / "pyltspice" / "data" / "sym" / "OpAmps" / "LM224.asy"


def _close_clean(win: SymbolWindow):
    win.doc.undo.setClean()
    win.close()


def test_blank_symbol_edit_undo_redo_and_roundtrip(qapp, tmp_path):
    win = SymbolWindow.new_blank(symbol_type="BLOCK", name="MyFilter")
    assert win.sym.symbol_type == "BLOCK"
    assert not win.is_modified
    assert win.title == "MyFilter.asy"

    # Add every supported graphic primitive, text, pins, attributes, and windows
    win.add_rect(-64, -48, 64, 48)
    win.add_line(-64, 0, -48, 0, style=1)
    win.add_circle(-16, -16, 16, 16)
    win.add_arc(-32, -32, 32, 32, 0, -32, 32, 0)
    win.add_text(0, 0, "LPF", justify="Center", size=2)
    win.add_pin(-64, -16, "IN", order=1, justify="LEFT", offset=8)
    win.add_pin(64, -16, "OUT", order=2, justify="RIGHT", offset=8)
    win.add_pin(0, 48, "GND", justify="BOTTOM", offset=8)  # auto order -> 3
    win.add_window("SpiceModel", -64, 64, justify="Left", size=1)
    win.set_attributes(
        symbol_type="BLOCK",
        Prefix="X",
        Value="MyFilter",
        SpiceModel="MY_FILTER",
        Value2="fc=1k",
        SpiceLine="R=10k",
        SpiceLine2="C=15.9n",
        Description="Low-pass filter block",
        ModelFile="myfilter.sub",
    )

    assert win.is_modified
    assert win.title.endswith("*")
    assert len(win.sym.shapes) == 4
    assert len(win.sym.texts) == 1
    assert len(win.sym.pins) == 3
    assert [p.order for p in win.sym.pins] == [1, 2, 3]
    assert 38 in win.sym.windows  # SpiceModel

    # Undo/redo attributes and last pin
    win.undo()
    assert "ModelFile" not in win.sym.attrs
    win.undo()
    assert 38 not in win.sym.windows
    win.redo()
    assert 38 in win.sym.windows
    win.redo()
    assert win.sym.attrs["ModelFile"] == "myfilter.sub"

    # Save to .asy and verify exact round-trip via model.asy.load_asy
    out = tmp_path / "MyFilter.asy"
    assert win.save_as(out)
    assert not win.is_modified
    assert win.path == out
    assert win.title == "MyFilter.asy"

    reloaded = asy.load_asy(out)
    assert reloaded.symbol_type == "BLOCK"
    assert len(reloaded.shapes) == 4
    assert [(s.kind, s.coords, s.style) for s in reloaded.shapes] == [
        ("RECTANGLE", [-64, -48, 64, 48], 0),
        ("LINE", [-64, 0, -48, 0], 1),
        ("CIRCLE", [-16, -16, 16, 16], 0),
        ("ARC", [-32, -32, 32, 32, 0, -32, 32, 0], 0),
    ]
    assert len(reloaded.texts) == 1
    assert reloaded.texts[0] == asy.Text(0, 0, "Center", 2, "LPF")
    assert [(p.x, p.y, p.just, p.offset, p.name, p.order) for p in reloaded.pins] == [
        (-64, -16, "LEFT", 8, "IN", 1),
        (64, -16, "RIGHT", 8, "OUT", 2),
        (0, 48, "BOTTOM", 8, "GND", 3),
    ]
    assert reloaded.attrs == win.sym.attrs
    assert reloaded.windows == win.sym.windows
    assert format_asy(reloaded) == format_asy(win.sym)

    _close_clean(win)


def test_move_and_delete_with_undo(qapp):
    win = SymbolWindow.new_blank(symbol_type="CELL", name="Part1")
    win.add_line(0, 0, 32, 0)
    win.add_text(16, 16, "R")
    win.add_pin(32, 0, "A", order=1)

    # Move line, text, pin, and window 0
    assert win.move_object(win.sym.shapes[0], 16, -16)
    assert win.sym.shapes[0].coords == [16, -16, 48, -16]

    assert win.move_object(win.sym.texts[0], -16, 16)
    assert (win.sym.texts[0].x, win.sym.texts[0].y) == (0, 32)

    assert win.move_object(win.sym.pins[0], 16, 0)
    assert (win.sym.pins[0].x, win.sym.pins[0].y) == (48, 0)

    w0_before = (win.sym.windows[0].x, win.sym.windows[0].y)
    assert win.move_object(WindowRef(0, win.sym.windows[0]), 16, 16)
    assert (win.sym.windows[0].x, win.sym.windows[0].y) == (w0_before[0] + 16, w0_before[1] + 16)

    # Delete each and undo back
    assert win.delete_object(win.sym.pins[0])
    assert len(win.sym.pins) == 0
    assert win.delete_object(win.sym.texts[0])
    assert len(win.sym.texts) == 0
    assert win.delete_object(win.sym.shapes[0])
    assert len(win.sym.shapes) == 0
    assert win.delete_object(0)
    assert 0 not in win.sym.windows

    # Undo all 4 deletes
    for _ in range(4):
        win.undo()
    assert len(win.sym.pins) == 1
    assert len(win.sym.texts) == 1
    assert len(win.sym.shapes) == 1
    assert 0 in win.sym.windows

    # Undo window move
    win.undo()
    assert (win.sym.windows[0].x, win.sym.windows[0].y) == w0_before

    _close_clean(win)


def test_load_edit_and_save_bundled_asy(qapp, tmp_path):
    assert BUNDLED_LM224.exists()
    win = SymbolWindow.open_file(BUNDLED_LM224)
    orig_pin_count = len(win.sym.pins)
    assert win.sym.symbol_type == "CELL"
    assert orig_pin_count == 5
    assert not win.is_modified

    # Edit attribute & add a pin
    win.set_attributes(Description="Modified LM224 symbol")
    win.add_pin(32, 96, "COMP", order=6, justify="RIGHT", offset=8)
    assert win.is_modified
    assert len(win.sym.pins) == 6

    dest = tmp_path / "LM224_mod.asy"
    assert win.save_as(dest)
    assert not win.is_modified

    reloaded = asy.load_asy(dest)
    assert reloaded.attrs["Description"] == "Modified LM224 symbol"
    assert len(reloaded.pins) == 6
    assert reloaded.pins[-1].name == "COMP"
    assert reloaded.pins[-1].order == 6

    _close_clean(win)


@needs_lib
def test_load_and_roundtrip_library_asy(qapp, tmp_path):
    res_asy = config.SYM_DIR / "res.asy"
    if not res_asy.exists():
        candidates = list(config.SYM_DIR.glob("*.asy"))
        assert candidates
        res_asy = candidates[0]

    orig = asy.load_asy(res_asy)
    win = SymbolWindow.open_file(res_asy)
    out = tmp_path / res_asy.name
    assert win.save_as(out)
    reloaded = asy.load_asy(out)

    assert reloaded.symbol_type == orig.symbol_type
    assert len(reloaded.shapes) == len(orig.shapes)
    assert len(reloaded.pins) == len(orig.pins)
    assert reloaded.attrs == orig.attrs
    assert reloaded.windows == orig.windows

    _close_clean(win)


def test_create_symbol_from_schematic(qapp, tmp_path):
    sch = asc.Schematic(
        items=[
            asc.Flag(0, 0, "VIN", iopin="In"),
            asc.Flag(0, 64, "CLK", iopin="In"),
            asc.Flag(128, 0, "VOUT", iopin="Out"),
            asc.Flag(128, 64, "BUS", iopin="BiDir"),
            asc.Flag(64, 128, "0"),                 # ground: ignored
            asc.Flag(64, 64, "INTERNAL_NET"),       # plain net label: ignored
            asc.Flag(0, 128, "vin", iopin="In"),    # duplicate (case-insensitive): ignored
        ]
    )
    asc_path = tmp_path / "sub_stage.asc"
    sch.save(asc_path)

    ports = pins_from_schematic(asc_path)
    assert ports == [
        ("VIN", "In"),
        ("CLK", "In"),
        ("VOUT", "Out"),
        ("BUS", "BiDir"),
    ]

    sym = create_symbol_from_schematic(asc_path)
    assert sym.symbol_type == "BLOCK"
    assert sym.name == "sub_stage"
    assert len(sym.shapes) == 1 and sym.shapes[0].kind == "RECTANGLE"
    assert 0 in sym.windows and 3 in sym.windows
    assert len(sym.pins) == 4

    # All coordinates must lie on the 16-unit grid
    for c in sym.shapes[0].coords:
        assert c % GRID == 0
    for p in sym.pins:
        assert p.x % GRID == 0 and p.y % GRID == 0

    by_name = {p.name: p for p in sym.pins}
    assert by_name["VIN"].just == "LEFT"
    assert by_name["CLK"].just == "LEFT"
    assert by_name["VOUT"].just == "RIGHT"
    # BiDir balanced to the shorter side (right had 1 vs left had 2)
    assert by_name["BUS"].just == "RIGHT"
    assert [by_name[n].order for n in ("VIN", "CLK", "VOUT", "BUS")] == [1, 2, 3, 4]

    # Open in SymbolWindow.from_schematic, save, and reload
    win = SymbolWindow.from_schematic(asc_path)
    asy_out = tmp_path / "sub_stage.asy"
    assert win.save_as(asy_out)
    reloaded = asy.load_asy(asy_out)
    assert [p.name for p in reloaded.pins] == [p.name for p in sym.pins]
    assert reloaded.symbol_type == "BLOCK"

    _close_clean(win)


def test_offscreen_render_and_interactive_drawing(qapp):
    win = SymbolWindow.new_blank(symbol_type="BLOCK", name="RenderTest")
    win.add_rect(-64, -48, 64, 48)
    win.add_line(-32, 0, 32, 0)
    win.add_circle(-16, -16, 16, 16)
    win.add_arc(-32, -32, 32, 32, 0, -32, 32, 0)
    win.add_text(0, -32, "AMP", justify="Center", size=2)
    win.add_pin(-64, 0, "IN", order=1, justify="LEFT", offset=8)
    win.add_pin(64, 0, "OUT", order=2, justify="RIGHT", offset=8)
    win.resize(640, 480)
    win.show()
    qapp.processEvents()

    # Zoom & grid controls
    s0 = win.view.transform().m11()
    win.zoom_in()
    assert win.view.transform().m11() > s0
    win.zoom_out()
    win.zoom_to_fit()
    win.toggle_grid(False)
    assert not win.view.show_grid
    win.toggle_grid(True)
    assert win.view.show_grid

    # Render offscreen to QImage (requires QPoint() target offset in PySide6)
    img = QImage(win.size(), QImage.Format_ARGB32)
    img.fill(Qt.white)
    painter = QPainter(img)
    win.render(painter, QPoint())
    painter.end()
    assert not img.isNull()
    assert img.width() == 640 and img.height() == 480

    # Interactive mouse draw in line mode (no modal dialog)
    win.set_mode("line")
    assert win.mode == "line"
    before_shapes = len(win.sym.shapes)
    p1 = QPointF(win.view.mapFromScene(QPointF(0, 0)))
    p2 = QPointF(win.view.mapFromScene(QPointF(48, 32)))
    ev1 = QMouseEvent(QMouseEvent.MouseButtonPress, p1, p1, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    ev2 = QMouseEvent(QMouseEvent.MouseButtonPress, p2, p2, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    win.view.mousePressEvent(ev1)
    win.view.mousePressEvent(ev2)
    assert len(win.sym.shapes) == before_shapes + 1
    assert win.sym.shapes[-1].kind == "LINE"

    # Right-click returns to select mode
    ev_r = QMouseEvent(QMouseEvent.MouseButtonPress, p2, p2, Qt.RightButton, Qt.RightButton, Qt.NoModifier)
    win.view.mousePressEvent(ev_r)
    assert win.mode == "select"

    _close_clean(win)


def test_write_asy_helper_updates_path(tmp_path):
    sym = asy.Symbol(
        name="Simple",
        symbol_type="CELL",
        shapes=[asy.Shape("LINE", [0, 0, 0, 64], 0)],
        pins=[
            asy.Pin(0, 0, "NONE", 0, {"PinName": "A", "SpiceOrder": "1"}),
            asy.Pin(0, 64, "NONE", 0, {"PinName": "B", "SpiceOrder": "2"}),
        ],
    )
    out = tmp_path / "Simple.asy"
    written = write_asy(sym, out)
    assert written == out
    assert sym.path == out
    reloaded = asy.load_asy(out)
    assert len(reloaded.pins) == 2
    assert reloaded.shapes[0].coords == [0, 0, 0, 64]
