"""Self-contained LTspice symbol (.asy) editor MDI child window.

Provides:
- `.asy` serialization (`format_asy`, `write_asy`) round-tripping with `model.asy`
- `SymbolDocument`: model + `QUndoStack` snapshot undo/redo + dirty tracking
- `SymbolScene` / `SymbolView`: 16-unit grid canvas with LTspice theme colors,
  origin crosshair, shapes, texts, pins (with PinName & SpiceOrder badge), and
  attribute windows
- `SymbolWindow(QWidget)`: interactive & programmatic symbol editor suitable for
  embedding in `MainWindow`'s MDI area
- `pins_from_schematic` / `create_symbol_from_schematic`: auto-generate a neat
  rectangular `BLOCK` symbol from a schematic's I/O port flags
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsView,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..model import asc, asy
from ..model.asy import ATTR_WINDOW, WINDOW_ATTR, Pin, Shape, Symbol, Text, Window
from ..model.geometry import GRID, TextFrame
from ..model.textio import write_text
from .render import draw_text, make_pen, shape_path, text_bounds
from .theme import theme

PICK_WIDTH = 8.0

PIN_JUSTS = ("LEFT", "RIGHT", "TOP", "BOTTOM", "VLEFT", "VRIGHT", "VTOP", "VBOTTOM", "NONE")
TEXT_JUSTS = ("Left", "Center", "Right", "Top", "Bottom", "VLeft", "VCenter", "VRight", "VTop", "VBottom")
WINDOW_JUSTS = TEXT_JUSTS + ("Invisible",)
ATTR_KEYS = (
    "Prefix",
    "SpiceModel",
    "Value",
    "Value2",
    "SpiceLine",
    "SpiceLine2",
    "Description",
    "ModelFile",
)
SYMBOL_TYPES = ("CELL", "BLOCK")
MODES = ("select", "delete", "line", "rect", "circle", "arc", "text", "pin", "window")


# ---------------------------------------------------------------- .asy I/O

def format_asy(sym: Symbol) -> str:
    """Serialize a `Symbol` to LTspice `.asy` format (round-trips with `asy.parse_asy`)."""
    lines = ["Version 4", f"SymbolType {sym.symbol_type or 'CELL'}"]
    for s in sym.shapes:
        coords = " ".join(str(int(v)) for v in s.coords)
        style_part = f" {int(s.style)}" if s.style else ""
        lines.append(f"{s.kind} Normal {coords}{style_part}")
    for t in sym.texts:
        lines.append(f"TEXT {int(t.x)} {int(t.y)} {t.just} {int(t.size)} {t.text}")
    for idx, w in sym.windows.items():
        lines.append(f"WINDOW {int(idx)} {int(w.x)} {int(w.y)} {w.just} {int(w.size)}")
    for k, v in sym.attrs.items():
        lines.append(f"SYMATTR {k} {v}")
    for p in sym.pins:
        lines.append(f"PIN {int(p.x)} {int(p.y)} {p.just} {int(p.offset)}")
        for k, v in p.attrs.items():
            lines.append(f"PINATTR {k} {v}")
    return "\n".join(lines) + "\n"


def write_asy(sym: Symbol, path: Path | str | None = None) -> Path:
    """Write `sym` to `path` (or `sym.path`), updating `sym.path` and `sym.name`."""
    target = Path(path) if path is not None else sym.path
    if target is None:
        raise ValueError("No path specified for saving symbol")
    write_text(target, format_asy(sym))
    sym.path = target
    sym.name = target.stem
    return target


# ---------------------------------------------------------------- schematic -> symbol

def pins_from_schematic(source) -> list[tuple[str, str]]:
    """Extract unique `(pin_name, direction)` I/O ports from a schematic.

    `source` may be a `Path`/`str` to an `.asc` file, an `asc.Schematic`,
    or a `SchematicDocument` (having a `.sch` attribute).
    """
    if isinstance(source, (str, Path)):
        sch = asc.load_asc(Path(source))
    elif hasattr(source, "sch"):
        sch = source.sch
    else:
        sch = source

    ports: list[tuple[str, str]] = []
    seen: set[str] = set()
    for f in sch.flags:
        if f.iopin and f.name != "0" and f.name.lower() not in seen:
            seen.add(f.name.lower())
            ports.append((f.name, f.iopin))
    return ports


def create_symbol_from_schematic(source, name: str | None = None) -> Symbol:
    """Create a neat rectangular `BLOCK` symbol from a schematic's I/O ports.

    `In` ports are placed on the left edge, `Out` ports on the right edge, and
    `BiDir` (or other) ports are distributed to keep both sides balanced.
    Pin `SpiceOrder` follows the schematic's port order (1..N).
    """
    if isinstance(source, (str, Path)):
        p = Path(source)
        sch = asc.load_asc(p)
        sym_name = name or p.stem
    elif hasattr(source, "sch"):
        sch = source.sch
        sym_name = name or (sch.path.stem if sch.path else "Block")
    else:
        sch = source
        sym_name = name or (sch.path.stem if getattr(sch, "path", None) else "Block")

    ports = pins_from_schematic(sch)
    left: list[tuple[int, str]] = []
    right: list[tuple[int, str]] = []
    bidir: list[tuple[int, str]] = []

    for order, (pname, direction) in enumerate(ports, start=1):
        d = (direction or "").lower()
        if d == "in":
            left.append((order, pname))
        elif d == "out":
            right.append((order, pname))
        else:
            bidir.append((order, pname))

    for item in bidir:
        if len(left) <= len(right):
            left.append(item)
        else:
            right.append(item)

    rows = max(len(left), len(right), 1)
    longest = max((len(pname) for pname, _ in ports), default=4)
    half_w = max(64, ((longest * 10 + 48 + GRID - 1) // GRID) * GRID)
    h = 32 * rows + 32
    top = -((h // 2) // GRID) * GRID
    bottom = top + h

    sym = Symbol(
        name=sym_name,
        symbol_type="BLOCK",
        shapes=[Shape("RECTANGLE", [-half_w, top, half_w, bottom], 0)],
        windows={
            0: Window(-half_w, top - GRID, "Left", 2),
            3: Window(-half_w, bottom + GRID, "Left", 2),
        },
        attrs={},
    )

    for side, entries, x in (("LEFT", left, -half_w), ("RIGHT", right, half_w)):
        for row, (order, pname) in enumerate(entries):
            y = top + 32 + 32 * row
            sym.pins.append(
                Pin(x, y, side, 8, {"PinName": pname, "SpiceOrder": str(order)})
            )

    return sym


# ---------------------------------------------------------------- document + undo

class _SymbolSnapshot(QUndoCommand):
    """Undo command holding serialized `.asy` text before and after an edit."""

    def __init__(self, doc: "SymbolDocument", before: str, after: str, label: str):
        super().__init__(label)
        self.doc = doc
        self.before = before
        self.after = after
        self._first = True

    def redo(self):
        if self._first:
            self._first = False
            return
        self.doc._restore(self.after)

    def undo(self):
        self.doc._restore(self.before)


class SymbolDocument(QObject):
    """Editable symbol model with `QUndoStack` history and dirty tracking."""

    changed = Signal()

    def __init__(self, sym: Symbol | None = None, parent=None):
        super().__init__(parent)
        self.sym = sym or Symbol(name="Symbol1", symbol_type="BLOCK")
        self.undo = QUndoStack(self)
        self.undo.setUndoLimit(200)
        self._before: str | None = None

    @classmethod
    def open(cls, path: Path | str) -> "SymbolDocument":
        p = Path(path)
        return cls(asy.load_asy(p))

    @classmethod
    def new_blank(cls, symbol_type: str = "BLOCK", name: str = "Symbol1") -> "SymbolDocument":
        stype = symbol_type.upper() if symbol_type else "BLOCK"
        sym = Symbol(
            name=name,
            symbol_type=stype,
            windows={
                0: Window(0, -32, "Left", 2),
                3: Window(0, 32, "Left", 2),
            },
            attrs={},
        )
        return cls(sym)

    @property
    def path(self) -> Path | None:
        return self.sym.path

    @property
    def title(self) -> str:
        if self.sym.path is not None:
            return self.sym.path.name
        base = self.sym.name or "Symbol1"
        return base if base.lower().endswith(".asy") else f"{base}.asy"

    @property
    def modified(self) -> bool:
        return not self.undo.isClean()

    def begin(self):
        if self._before is None:
            self._before = format_asy(self.sym)

    def commit(self, label: str = "Edit"):
        before, self._before = self._before, None
        after = format_asy(self.sym)
        if before is not None and before != after:
            self.undo.push(_SymbolSnapshot(self, before, after, label))
        self.changed.emit()

    def abort(self):
        if self._before is not None:
            self._restore(self._before)
            self._before = None

    def _restore(self, text: str):
        fresh = asy.parse_asy(text, name=self.sym.name, path=self.sym.path)
        self.sym.symbol_type = fresh.symbol_type
        self.sym.shapes[:] = fresh.shapes
        self.sym.texts[:] = fresh.texts
        self.sym.windows.clear()
        self.sym.windows.update(fresh.windows)
        self.sym.attrs.clear()
        self.sym.attrs.update(fresh.attrs)
        self.sym.pins[:] = fresh.pins
        self.changed.emit()

    def save(self, path: Path | str | None = None) -> Path:
        saved = write_asy(self.sym, path)
        self.undo.setClean()
        self.changed.emit()
        return saved


# ---------------------------------------------------------------- graphics items

def _stroke_path(path: QPainterPath, width: float = PICK_WIDTH) -> QPainterPath:
    stroker = QPainterPathStroker()
    stroker.setWidth(width)
    return stroker.createStroke(path) | path


@dataclass
class WindowRef:
    """Reference pairing a `WINDOW` index with its `Window` object."""
    index: int
    window: Window


class _SymItem(QGraphicsItem):
    """Base graphics item for objects on a symbol canvas."""

    def __init__(self, obj):
        super().__init__()
        self.obj = obj
        self.selected_flag = False
        self._path = QPainterPath()
        self._bounds = QRectF()

    def set_selected_flag(self, on: bool):
        if on != self.selected_flag:
            self.selected_flag = on
            self.update()

    def color(self, key: str) -> QColor:
        return theme().color("selected" if self.selected_flag else key)

    def boundingRect(self) -> QRectF:
        return self._bounds

    def shape(self) -> QPainterPath:
        return self._path


class _SymShapeItem(_SymItem):
    def __init__(self, s: Shape, fill_block: bool = False):
        super().__init__(s)
        self.fill_block = fill_block and s.kind == "RECTANGLE"
        self.setZValue(1)
        self._geom = shape_path(s.kind, s.coords)
        self._path = _stroke_path(self._geom)
        if self.fill_block:
            self._path.addPath(self._geom)
        self._bounds = self._path.boundingRect().adjusted(-4, -4, 4, 4)

    def paint(self, p: QPainter, opt, widget=None):
        s: Shape = self.obj
        if self.fill_block:
            p.setBrush(QBrush(theme().color("component_fill")))
        else:
            p.setBrush(Qt.NoBrush)
        p.setPen(make_pen(self.color("component"), style=s.style))
        p.drawPath(self._geom)


class _SymTextItem(_SymItem):
    def __init__(self, t: Text):
        super().__init__(t)
        self.setZValue(3)
        self._frame = TextFrame.from_just(t.just)
        r = text_bounds(t.x, t.y, self._frame, t.size, t.text or " ")
        self._path = QPainterPath()
        self._path.addRect(r.adjusted(-4, -4, 4, 4))
        self._bounds = self._path.boundingRect().adjusted(-2, -2, 2, 2)

    def paint(self, p: QPainter, opt, widget=None):
        t: Text = self.obj
        p.setPen(self.color("component"))
        draw_text(p, t.x, t.y, self._frame, t.size, t.text)
        if self.selected_flag:
            pen = QPen(theme().color("selected"))
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(self._bounds.adjusted(2, 2, -2, -2))


class _SymPinItem(_SymItem):
    """Pin square at `(pin.x, pin.y)` plus PinName label and SpiceOrder badge."""

    PIN_HALF = 4.0

    def __init__(self, pin: Pin):
        super().__init__(pin)
        self.setZValue(4)
        self._label_layout = self._compute_label(pin)
        path = QPainterPath()
        path.addRect(QRectF(pin.x - 8, pin.y - 8, 16, 16))
        if self._label_layout is not None:
            lx, ly, frame, text = self._label_layout
            path.addRect(text_bounds(lx, ly, frame, 1, text).adjusted(-2, -2, 2, 2))
        # include SpiceOrder badge area
        path.addRect(QRectF(pin.x - 14, pin.y - 18, 28, 14))
        self._path = path
        self._bounds = path.boundingRect().adjusted(-4, -4, 4, 4)

    @staticmethod
    def _compute_label(pin: Pin):
        if not pin.name:
            return None
        j = pin.just.upper()
        if j == "NONE":
            return None
        off = pin.offset
        dx, dy, just = {
            "LEFT": (off, 0, "Left"),
            "RIGHT": (-off, 0, "Right"),
            "TOP": (0, off, "Top"),
            "BOTTOM": (0, -off, "Bottom"),
            "VLEFT": (0, -off, "VLeft"),
            "VRIGHT": (0, off, "VRight"),
            "VTOP": (off, 0, "VTop"),
            "VBOTTOM": (-off, 0, "VBottom"),
        }.get(j, (off, 0, "Left"))
        return (pin.x + dx, pin.y + dy, TextFrame.from_just(just), pin.name)

    def paint(self, p: QPainter, opt, widget=None):
        pin: Pin = self.obj
        # Pin square
        pen = make_pen(self.color("unconnected"))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        r = self.PIN_HALF
        p.drawRect(QRectF(pin.x - r, pin.y - r, 2 * r, 2 * r))
        # Center dot
        p.setBrush(QBrush(self.color("unconnected")))
        p.drawEllipse(QPointF(pin.x, pin.y), 1.5, 1.5)

        # PinName label
        if self._label_layout is not None:
            lx, ly, frame, text = self._label_layout
            p.setPen(self.color("component"))
            draw_text(p, lx, ly, frame, 1, text)

        # SpiceOrder badge (small pill above pin)
        order = pin.order
        badge_text = f"#{order}" if order else "#?"
        p.save()
        font = QFont()
        font.setPixelSize(9)
        font.setBold(True)
        p.setFont(font)
        badge_rect = QRectF(pin.x - 11, pin.y - 16, 22, 11)
        bg = theme().color("selected") if self.selected_flag else theme().color("flag_graphic")
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(badge_rect, 2.5, 2.5)
        # Contrast text on badge
        luma = 0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()
        p.setPen(QColor("#000000") if luma > 140 else QColor("#ffffff"))
        p.drawText(badge_rect, Qt.AlignCenter, badge_text)
        p.restore()


class _SymWindowItem(_SymItem):
    """Attribute placeholder window (InstName, Value, SpiceModel, etc.)."""

    def __init__(self, ref: WindowRef, sym: Symbol):
        super().__init__(ref)
        self.sym = sym
        self.setZValue(3)
        w = ref.window
        self._invisible = w.just == "Invisible"
        just = "Left" if self._invisible else w.just
        self._frame = TextFrame.from_just(just)
        self._text = self._display_text(ref.index, sym)
        r = text_bounds(w.x, w.y, self._frame, w.size, self._text)
        self._text_rect = r
        self._path = QPainterPath()
        self._path.addRect(r.adjusted(-4, -4, 4, 4))
        self._bounds = self._path.boundingRect().adjusted(-2, -2, 2, 2)

    @staticmethod
    def _display_text(idx: int, sym: Symbol) -> str:
        key = WINDOW_ATTR.get(idx, f"Window{idx}")
        if key == "InstName":
            prefix = sym.attrs.get("Prefix", "U" if sym.symbol_type == "CELL" else "X")
            return f"<{prefix}?>"
        val = sym.attrs.get(key)
        if val:
            return val
        return f"<{key}>"

    def paint(self, p: QPainter, opt, widget=None):
        w = self.obj.window
        color = self.color("attribute")
        if self._invisible:
            color = QColor(color)
            color.setAlpha(110)
        p.setPen(color)
        draw_text(p, w.x, w.y, self._frame, w.size, self._text)
        # Subtle dashed outline so attribute windows are clearly identifiable
        box_pen = QPen(theme().color("selected") if self.selected_flag else color)
        box_pen.setCosmetic(True)
        box_pen.setStyle(Qt.DotLine)
        p.setPen(box_pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(self._text_rect.adjusted(-2, -1, 2, 1))


# ---------------------------------------------------------------- scene & view

class SymbolScene(QGraphicsScene):
    """QGraphicsScene visualizing a `Symbol`."""

    def __init__(self, sym: Symbol, parent=None):
        super().__init__(parent)
        self.sym = sym
        self.items_by_obj: dict[int, _SymItem] = {}
        self.selected_obj = None
        self.rebuild()

    def rebuild(self):
        self.clear()
        self.items_by_obj = {}
        is_block = self.sym.symbol_type.upper() == "BLOCK"
        for s in self.sym.shapes:
            it = _SymShapeItem(s, fill_block=is_block)
            self.addItem(it)
            self.items_by_obj[id(s)] = it
        for t in self.sym.texts:
            it = _SymTextItem(t)
            self.addItem(it)
            self.items_by_obj[id(t)] = it
        for idx, w in self.sym.windows.items():
            ref = WindowRef(idx, w)
            it = _SymWindowItem(ref, self.sym)
            self.addItem(it)
            self.items_by_obj[id(w)] = it
        for pin in self.sym.pins:
            it = _SymPinItem(pin)
            self.addItem(it)
            self.items_by_obj[id(pin)] = it

        if self.selected_obj is not None:
            self.select_object(self.selected_obj)

        r = self.itemsBoundingRect().united(QRectF(-256, -256, 512, 512))
        self.setSceneRect(r.adjusted(-1024, -1024, 1024, 1024))

    def select_object(self, obj):
        self.selected_obj = obj
        target_id = id(obj.window) if isinstance(obj, WindowRef) else id(obj)
        for key, item in self.items_by_obj.items():
            item.set_selected_flag(obj is not None and key == target_id)

    def item_at(self, pos: QPointF) -> _SymItem | None:
        for it in self.items(pos):
            if isinstance(it, _SymItem):
                return it
        return None


class SymbolView(QGraphicsView):
    """Interactive symbol canvas with grid dots, origin crosshair, zoom/pan, and drawing."""

    mouse_moved = Signal(float, float)
    zoom_changed = Signal(float)
    ZOOM_STEP = 1.25

    def __init__(self, scene: SymbolScene, owner: "SymbolWindow", parent=None):
        super().__init__(scene, parent)
        self.owner = owner
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.show_grid = True
        self._pan_from: QPointF | None = None
        self._drag_item: _SymItem | None = None
        self._drag_start: QPointF | None = None
        self._drag_delta: tuple[int, int] = (0, 0)
        self._draw_pts: list[tuple[int, int]] = []
        self._hover_pt: tuple[int, int] = (0, 0)

    def snap(self, p: QPointF) -> tuple[int, int]:
        return (int(round(p.x() / GRID) * GRID), int(round(p.y() / GRID) * GRID))

    def cancel_draw(self):
        self._draw_pts.clear()
        self.viewport().update()

    # -- zoom & pan
    def zoom(self, factor: float, about: QPointF | None = None):
        if about is None:
            about = self.mapToScene(self.viewport().rect().center())
        s = self.transform().m11() * factor
        if not 0.05 < s < 40.0:
            return
        vp = self.mapFromScene(about)
        self.scale(factor, factor)
        delta = self.mapToScene(vp) - about
        self.translate(delta.x(), delta.y())
        self.zoom_changed.emit(self.transform().m11())

    def zoom_to_fit(self):
        sc = self.scene()
        rect = QRectF()
        for it in sc.items():
            rect = rect.united(it.sceneBoundingRect())
        if rect.isEmpty():
            rect = QRectF(-128, -128, 256, 256)
        self.fitInView(rect.adjusted(-48, -48, 48, 48), Qt.KeepAspectRatio)
        self.zoom_changed.emit(self.transform().m11())

    def pan_by(self, dx: float, dy: float):
        s = self.transform().m11()
        self.translate(dx / s, dy / s)

    # -- painting
    def drawBackground(self, p: QPainter, rect: QRectF):
        p.fillRect(rect, theme().color("background"))
        if self.show_grid:
            s = max(self.transform().m11(), 0.05)
            step = GRID
            while step * s < 6:
                step *= 2
            p.setPen(theme().color("grid"))
            x0 = int(rect.left() // step) * step
            y0 = int(rect.top() // step) * step
            pts = []
            y = y0
            while y <= rect.bottom():
                x = x0
                while x <= rect.right():
                    pts.append(QPointF(x, y))
                    x += step
                y += step
            p.drawPoints(pts)

        # Origin (0, 0) crosshair
        origin_color = QColor(theme().color("grid"))
        origin_color.setAlpha(150)
        pen = QPen(origin_color)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.drawLine(QPointF(rect.left(), 0), QPointF(rect.right(), 0))
        p.drawLine(QPointF(0, rect.top()), QPointF(0, rect.bottom()))
        p.setPen(make_pen(origin_color))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(0, 0), 4, 4)

    def drawForeground(self, p: QPainter, rect: QRectF):
        mode = self.owner.mode
        if not self._draw_pts or mode not in ("line", "rect", "circle", "arc"):
            return
        pen = make_pen(theme().color("sprite"), style=1)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        hx, hy = self._hover_pt
        if mode == "line":
            x1, y1 = self._draw_pts[0]
            p.drawLine(QPointF(x1, y1), QPointF(hx, hy))
        elif mode == "rect":
            x1, y1 = self._draw_pts[0]
            p.drawRect(QRectF(QPointF(x1, y1), QPointF(hx, hy)).normalized())
        elif mode == "circle":
            x1, y1 = self._draw_pts[0]
            p.drawEllipse(QRectF(QPointF(x1, y1), QPointF(hx, hy)).normalized())
        elif mode == "arc":
            if len(self._draw_pts) == 1:
                x1, y1 = self._draw_pts[0]
                p.drawRect(QRectF(QPointF(x1, y1), QPointF(hx, hy)).normalized())
            elif len(self._draw_pts) == 2:
                (x1, y1), (x2, y2) = self._draw_pts
                r = QRectF(QPointF(x1, y1), QPointF(x2, y2)).normalized()
                p.drawRect(r)
                p.drawLine(r.center(), QPointF(hx, hy))
            elif len(self._draw_pts) == 3:
                (x1, y1), (x2, y2), (sx, sy) = self._draw_pts
                p.drawPath(shape_path("ARC", [x1, y1, x2, y2, sx, sy, hx, hy]))

    # -- mouse & keyboard events
    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        if not d:
            return
        factor = self.ZOOM_STEP if d > 0 else 1.0 / self.ZOOM_STEP
        about = self.mapToScene(ev.position().toPoint())
        self.zoom(factor, about)

    def mousePressEvent(self, ev):
        sp = self.mapToScene(ev.position().toPoint())
        sx, sy = self.snap(sp)
        self._hover_pt = (sx, sy)

        if ev.button() == Qt.RightButton:
            if self._draw_pts:
                self.cancel_draw()
            elif self.owner.mode != "select":
                self.owner.set_mode("select")
            return

        if ev.button() == Qt.MiddleButton:
            self._pan_from = ev.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return

        if ev.button() != Qt.LeftButton:
            return

        mode = self.owner.mode
        sc: SymbolScene = self.scene()

        if mode == "select":
            it = sc.item_at(sp)
            if it is not None:
                sc.select_object(it.obj)
                self._drag_item = it
                self._drag_start = QPointF(sx, sy)
                self._drag_delta = (0, 0)
            else:
                sc.select_object(None)
                self._pan_from = ev.position()
                self.viewport().setCursor(Qt.ClosedHandCursor)
            return

        if mode == "delete":
            it = sc.item_at(sp)
            if it is not None:
                self.owner.delete_object(it.obj)
            return

        if mode in ("line", "rect", "circle"):
            if not self._draw_pts:
                self._draw_pts = [(sx, sy)]
            else:
                x1, y1 = self._draw_pts[0]
                self._draw_pts.clear()
                if (x1, y1) != (sx, sy):
                    if mode == "line":
                        self.owner.add_line(x1, y1, sx, sy)
                    elif mode == "rect":
                        self.owner.add_rect(x1, y1, sx, sy)
                    elif mode == "circle":
                        self.owner.add_circle(x1, y1, sx, sy)
            self.viewport().update()
            return

        if mode == "arc":
            self._draw_pts.append((sx, sy))
            if len(self._draw_pts) == 4:
                (x1, y1), (x2, y2), (ax1, ay1), (ax2, ay2) = self._draw_pts
                self._draw_pts.clear()
                self.owner.add_arc(x1, y1, x2, y2, ax1, ay1, ax2, ay2)
            self.viewport().update()
            return

        if mode == "text":
            self.owner.prompt_add_text(sx, sy)
            return

        if mode == "pin":
            self.owner.prompt_add_pin(sx, sy)
            return

        if mode == "window":
            self.owner.prompt_add_window(sx, sy)
            return

    def mouseMoveEvent(self, ev):
        sp = self.mapToScene(ev.position().toPoint())
        sx, sy = self.snap(sp)
        self._hover_pt = (sx, sy)
        self.mouse_moved.emit(sx, sy)

        if self._pan_from is not None:
            d = ev.position() - self._pan_from
            self._pan_from = ev.position()
            self.pan_by(d.x(), d.y())
            return

        if self._drag_item is not None and self._drag_start is not None:
            dx = int(sx - self._drag_start.x())
            dy = int(sy - self._drag_start.y())
            self._drag_delta = (dx, dy)
            self._drag_item.setPos(dx, dy)
            return

        if self._draw_pts:
            self.viewport().update()

    def mouseReleaseEvent(self, ev):
        if self._pan_from is not None:
            self._pan_from = None
            self.viewport().unsetCursor()
            return

        if self._drag_item is not None:
            item = self._drag_item
            dx, dy = self._drag_delta
            self._drag_item = None
            self._drag_start = None
            self._drag_delta = (0, 0)
            item.setPos(0, 0)
            if dx or dy:
                self.owner.move_object(item.obj, dx, dy)
            return

    def mouseDoubleClickEvent(self, ev):
        if self.owner.mode != "select":
            return
        sp = self.mapToScene(ev.position().toPoint())
        it = self.scene().item_at(sp)
        if it is None:
            return
        if isinstance(it.obj, Pin):
            self.owner.prompt_edit_pin(it.obj)
        elif isinstance(it.obj, Text):
            self.owner.prompt_edit_text(it.obj)
        elif isinstance(it.obj, WindowRef):
            self.owner.prompt_edit_window(it.obj)

    def keyPressEvent(self, ev):
        key = ev.key()
        if key == Qt.Key_Escape:
            if self._draw_pts:
                self.cancel_draw()
            else:
                self.owner.set_mode("select")
            return
        if key in (Qt.Key_Delete, Qt.Key_Backspace) and self.owner.mode == "select":
            sel = self.scene().selected_obj
            if sel is not None:
                self.owner.delete_object(sel)
            return
        if key == Qt.Key_Space:
            self.zoom_to_fit()
            return
        super().keyPressEvent(ev)


# ---------------------------------------------------------------- dialogs

class PinDialog(QDialog):
    """Dialog for creating or editing a symbol `Pin`."""

    def __init__(self, parent=None, pin: Pin | None = None, default_order: int = 1):
        super().__init__(parent)
        self.setWindowTitle("Pin/Port Properties")
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(pin.name if pin else f"P{default_order}")
        self.order_spin = QSpinBox()
        self.order_spin.setRange(1, 9999)
        self.order_spin.setValue(pin.order if (pin and pin.order > 0) else default_order)

        self.just_combo = QComboBox()
        self.just_combo.addItems(PIN_JUSTS)
        cur_just = (pin.just.upper() if pin else "LEFT")
        idx = self.just_combo.findText(cur_just)
        self.just_combo.setCurrentIndex(max(0, idx))

        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(0, 256)
        self.offset_spin.setValue(pin.offset if pin else 8)

        form.addRow("Label (PinName):", self.name_edit)
        form.addRow("Netlist Order (SpiceOrder):", self.order_spin)
        form.addRow("Label Justification:", self.just_combo)
        form.addRow("Pin Label Offset:", self.offset_spin)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self) -> tuple[str, int, str, int]:
        return (
            self.name_edit.text().strip(),
            self.order_spin.value(),
            self.just_combo.currentText(),
            self.offset_spin.value(),
        )


class SymbolAttributesDialog(QDialog):
    """Dialog for editing `SymbolType` and `SYMATTR` attributes."""

    def __init__(self, parent=None, sym: Symbol | None = None):
        super().__init__(parent)
        self.setWindowTitle("Symbol Attribute Editor")
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.type_combo = QComboBox()
        self.type_combo.addItems(SYMBOL_TYPES)
        cur_type = (sym.symbol_type.upper() if sym else "CELL")
        idx = self.type_combo.findText(cur_type)
        self.type_combo.setCurrentIndex(max(0, idx))
        form.addRow("Symbol Type:", self.type_combo)

        self.fields: dict[str, QLineEdit] = {}
        for key in ATTR_KEYS:
            edit = QLineEdit(sym.attrs.get(key, "") if sym else "")
            self.fields[key] = edit
            form.addRow(f"{key}:", edit)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self) -> tuple[str, dict[str, str]]:
        attrs = {k: ed.text().strip() for k, ed in self.fields.items()}
        return self.type_combo.currentText(), attrs


class SymbolTextDialog(QDialog):
    """Dialog for adding/editing graphic text on a symbol."""

    def __init__(self, parent=None, text: Text | None = None):
        super().__init__(parent)
        self.setWindowTitle("Symbol Text")
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.text_edit = QLineEdit(text.text if text else "")
        self.just_combo = QComboBox()
        self.just_combo.addItems(TEXT_JUSTS)
        if text:
            idx = self.just_combo.findText(text.just)
            if idx >= 0:
                self.just_combo.setCurrentIndex(idx)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(0, 7)
        self.size_spin.setValue(text.size if text else 2)

        form.addRow("Text:", self.text_edit)
        form.addRow("Justification:", self.just_combo)
        form.addRow("Font Size (0–7):", self.size_spin)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self) -> tuple[str, str, int]:
        return (
            self.text_edit.text(),
            self.just_combo.currentText(),
            self.size_spin.value(),
        )


class AttributeWindowDialog(QDialog):
    """Dialog for placing/editing an attribute visibility `WINDOW`."""

    def __init__(self, parent=None, ref: WindowRef | None = None):
        super().__init__(parent)
        self.setWindowTitle("Attribute Window")
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.attr_combo = QComboBox()
        for idx, name in WINDOW_ATTR.items():
            self.attr_combo.addItem(f"{name} ({idx})", idx)
        if ref is not None:
            pos = self.attr_combo.findData(ref.index)
            if pos >= 0:
                self.attr_combo.setCurrentIndex(pos)

        self.just_combo = QComboBox()
        self.just_combo.addItems(WINDOW_JUSTS)
        if ref is not None:
            jpos = self.just_combo.findText(ref.window.just)
            if jpos >= 0:
                self.just_combo.setCurrentIndex(jpos)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(0, 7)
        self.size_spin.setValue(ref.window.size if ref else 2)

        form.addRow("Attribute:", self.attr_combo)
        form.addRow("Justification:", self.just_combo)
        form.addRow("Font Size (0–7):", self.size_spin)
        lay.addLayout(form)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self) -> tuple[int, str, int]:
        return (
            int(self.attr_combo.currentData()),
            self.just_combo.currentText(),
            self.size_spin.value(),
        )


# ---------------------------------------------------------------- main widget

class SymbolWindow(QWidget):
    """Self-contained Symbol Editor widget (suitable as an MDI child in `MainWindow`)."""

    status = Signal(str)
    coords_changed = Signal(str)
    title_changed = Signal()
    mode_changed = Signal(str)

    _MODE_HINTS = {
        "select": "Click to select, drag to move, double-click to edit, drag empty canvas to pan.",
        "delete": "Click a shape, pin, text, or attribute window to delete it.",
        "line": "Click start and end points to draw a line (right-click/Esc to cancel).",
        "rect": "Click opposite corners to draw a rectangle.",
        "circle": "Click opposite corners of the bounding box to draw a circle/ellipse.",
        "arc": "Click 4 points: bbox corner 1, bbox corner 2, arc start, arc end.",
        "text": "Click to place symbol text.",
        "pin": "Click to place a pin/port.",
        "window": "Click to place an attribute visibility window.",
    }

    def __init__(self, doc: SymbolDocument | None = None, parent=None):
        super().__init__(parent)
        self.doc = doc or SymbolDocument.new_blank()
        self.scene = SymbolScene(self.doc.sym, self)
        self._mode = "select"
        self._last_xy = (0, 0)
        self._fitted = False

        self.view = SymbolView(self.scene, self)
        self.toolbar = self._build_toolbar()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.toolbar)
        lay.addWidget(self.view, 1)

        self.doc.changed.connect(self._on_doc_changed)
        self.doc.undo.cleanChanged.connect(lambda _: self.title_changed.emit())
        self.view.mouse_moved.connect(self._on_mouse_moved)
        self.view.zoom_changed.connect(lambda _: self._emit_coords())
        self.setAttribute(Qt.WA_DeleteOnClose)

    # -- constructors
    @classmethod
    def new_blank(cls, symbol_type: str = "BLOCK", name: str = "Symbol1", parent=None) -> "SymbolWindow":
        return cls(SymbolDocument.new_blank(symbol_type=symbol_type, name=name), parent=parent)

    @classmethod
    def open_file(cls, path: Path | str, parent=None) -> "SymbolWindow":
        return cls(SymbolDocument.open(path), parent=parent)

    @classmethod
    def from_schematic(cls, asc_path_or_sch, name: str | None = None, parent=None) -> "SymbolWindow":
        sym = create_symbol_from_schematic(asc_path_or_sch, name=name)
        return cls(SymbolDocument(sym), parent=parent)

    # -- toolbar
    def _build_toolbar(self) -> QToolBar:
        tb = QToolBar("Symbol Tools", self)
        tb.setMovable(False)

        self._mode_group = QActionGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_actions: dict[str, QAction] = {}

        mode_specs = [
            ("select", "Select"),
            ("delete", "Delete"),
            ("line", "Line"),
            ("rect", "Rect"),
            ("circle", "Circle"),
            ("arc", "Arc"),
            ("text", "Text"),
            ("pin", "Pin"),
            ("window", "Window"),
        ]
        for key, label in mode_specs:
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(key == "select")
            act.triggered.connect(lambda _checked=False, m=key: self.set_mode(m))
            self._mode_group.addAction(act)
            self._mode_actions[key] = act
            tb.addAction(act)

        tb.addSeparator()

        act_attrs = QAction("Attributes", self)
        act_attrs.triggered.connect(self.edit_attributes)
        tb.addAction(act_attrs)

        tb.addSeparator()

        act_undo = QAction("Undo", self)
        act_undo.setShortcut(QKeySequence.Undo)
        act_undo.triggered.connect(self.undo)
        tb.addAction(act_undo)

        act_redo = QAction("Redo", self)
        act_redo.setShortcut(QKeySequence.Redo)
        act_redo.triggered.connect(self.redo)
        tb.addAction(act_redo)

        tb.addSeparator()

        act_zin = QAction("Zoom +", self)
        act_zin.triggered.connect(self.zoom_in)
        tb.addAction(act_zin)

        act_zout = QAction("Zoom -", self)
        act_zout.triggered.connect(self.zoom_out)
        tb.addAction(act_zout)

        act_fit = QAction("Fit", self)
        act_fit.triggered.connect(self.zoom_to_fit)
        tb.addAction(act_fit)

        self._act_grid = QAction("Grid", self)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.triggered.connect(lambda checked: self.toggle_grid(checked))
        tb.addAction(self._act_grid)

        return tb

    # -- properties
    @property
    def sym(self) -> Symbol:
        return self.doc.sym

    @property
    def undo_stack(self) -> QUndoStack:
        return self.doc.undo

    @property
    def path(self) -> Path | None:
        return self.doc.path

    @property
    def title(self) -> str:
        return self.doc.title + ("*" if self.is_modified else "")

    @property
    def is_modified(self) -> bool:
        return self.doc.modified

    @property
    def mode(self) -> str:
        return self._mode

    # -- lifecycle & signals
    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._fitted:
            self._fitted = True
            self.view.zoom_to_fit()
            self._emit_coords()

    def closeEvent(self, ev):
        if self.is_modified:
            ans = QMessageBox.question(
                self,
                "Save Symbol",
                f"Save changes to {self.doc.title}?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            )
            if ans == QMessageBox.Cancel:
                ev.ignore()
                return
            if ans == QMessageBox.Save and not self.save():
                ev.ignore()
                return
        super().closeEvent(ev)

    def _on_doc_changed(self):
        self.scene.rebuild()
        self.title_changed.emit()

    def _on_mouse_moved(self, x: float, y: float):
        self._last_xy = (int(x), int(y))
        self._emit_coords()

    def _emit_coords(self):
        x, y = self._last_xy
        pct = round(self.view.transform().m11() * 100)
        self.coords_changed.emit(f"X: {x}  Y: {y}  |  {pct}%")

    # -- mode & view controls
    def set_mode(self, mode: str):
        if mode not in MODES:
            raise ValueError(f"Unknown symbol editor mode: {mode!r}")
        self._mode = mode
        self.view.cancel_draw()
        act = self._mode_actions.get(mode)
        if act is not None:
            act.setChecked(True)
        self.status.emit(self._MODE_HINTS.get(mode, ""))
        self.mode_changed.emit(mode)

    def zoom_in(self):
        self.view.zoom(self.view.ZOOM_STEP)

    def zoom_out(self):
        self.view.zoom(1.0 / self.view.ZOOM_STEP)

    def zoom_to_fit(self):
        self.view.zoom_to_fit()

    def toggle_grid(self, show: bool | None = None):
        self.view.show_grid = (not self.view.show_grid) if show is None else bool(show)
        self._act_grid.setChecked(self.view.show_grid)
        self.view.viewport().update()

    def undo(self):
        self.doc.undo.undo()

    def redo(self):
        self.doc.undo.redo()

    # -- file operations
    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        self.doc.save(self.path)
        return True

    def save_as(self, path: Path | str | None = None) -> bool:
        if path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "Save Symbol As",
                self.doc.title,
                "LTspice Symbols (*.asy);;All Files (*)",
            )
            if not chosen:
                return False
            path = Path(chosen)
            if path.suffix.lower() != ".asy":
                path = path.with_suffix(".asy")
        self.doc.save(Path(path))
        return True

    # -- programmatic editing API (all undoable)
    def add_line(self, x1: int, y1: int, x2: int, y2: int, style: int = 0) -> Shape:
        shape = Shape("LINE", [int(x1), int(y1), int(x2), int(y2)], int(style))
        self.doc.begin()
        self.sym.shapes.append(shape)
        self.doc.commit("Add Line")
        return shape

    def add_rect(self, x1: int, y1: int, x2: int, y2: int, style: int = 0) -> Shape:
        shape = Shape("RECTANGLE", [int(x1), int(y1), int(x2), int(y2)], int(style))
        self.doc.begin()
        self.sym.shapes.append(shape)
        self.doc.commit("Add Rectangle")
        return shape

    def add_circle(self, x1: int, y1: int, x2: int, y2: int, style: int = 0) -> Shape:
        shape = Shape("CIRCLE", [int(x1), int(y1), int(x2), int(y2)], int(style))
        self.doc.begin()
        self.sym.shapes.append(shape)
        self.doc.commit("Add Circle")
        return shape

    def add_arc(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        sx: int,
        sy: int,
        ex: int,
        ey: int,
        style: int = 0,
    ) -> Shape:
        shape = Shape(
            "ARC",
            [int(x1), int(y1), int(x2), int(y2), int(sx), int(sy), int(ex), int(ey)],
            int(style),
        )
        self.doc.begin()
        self.sym.shapes.append(shape)
        self.doc.commit("Add Arc")
        return shape

    def add_text(
        self,
        x: int,
        y: int,
        text: str,
        justify: str = "Left",
        size: int = 2,
    ) -> Text:
        item = Text(int(x), int(y), justify, int(size), text)
        self.doc.begin()
        self.sym.texts.append(item)
        self.doc.commit("Add Text")
        return item

    def next_pin_order(self) -> int:
        return max((p.order for p in self.sym.pins), default=0) + 1

    def add_pin(
        self,
        x: int,
        y: int,
        name: str,
        order: int | None = None,
        justify: str = "LEFT",
        offset: int = 8,
    ) -> Pin:
        pin_order = self.next_pin_order() if order is None else int(order)
        attrs = {"PinName": str(name), "SpiceOrder": str(pin_order)}
        pin = Pin(int(x), int(y), justify.upper(), int(offset), attrs)
        self.doc.begin()
        self.sym.pins.append(pin)
        self.doc.commit("Add Pin")
        return pin

    def add_window(
        self,
        index: int | str,
        x: int,
        y: int,
        justify: str = "Left",
        size: int = 2,
    ) -> Window:
        if isinstance(index, str):
            if index not in ATTR_WINDOW:
                raise KeyError(f"Unknown window attribute: {index!r}")
            idx = ATTR_WINDOW[index]
        else:
            idx = int(index)
        win = Window(int(x), int(y), justify, int(size))
        self.doc.begin()
        self.sym.windows[idx] = win
        self.doc.commit("Add Attribute Window")
        return win

    def set_attributes(self, symbol_type: str | None = None, **attrs) -> None:
        """Update `SymbolType` and/or `SYMATTR` entries (empty/None removes a key)."""
        self.doc.begin()
        if symbol_type is not None:
            self.sym.symbol_type = symbol_type.upper()
        for k, v in attrs.items():
            if v is None or v == "":
                self.sym.attrs.pop(k, None)
            else:
                self.sym.attrs[k] = str(v)
        self.doc.commit("Edit Attributes")

    def delete_object(self, obj) -> bool:
        """Delete a shape, text, pin, or attribute window (undoable)."""
        self.doc.begin()
        removed = False
        if isinstance(obj, Shape) and obj in self.sym.shapes:
            self.sym.shapes.remove(obj)
            removed = True
        elif isinstance(obj, Text) and obj in self.sym.texts:
            self.sym.texts.remove(obj)
            removed = True
        elif isinstance(obj, Pin) and obj in self.sym.pins:
            self.sym.pins.remove(obj)
            removed = True
        elif isinstance(obj, WindowRef):
            if obj.index in self.sym.windows:
                del self.sym.windows[obj.index]
                removed = True
        elif isinstance(obj, int):
            if obj in self.sym.windows:
                del self.sym.windows[obj]
                removed = True
        elif isinstance(obj, Window):
            for idx, w in list(self.sym.windows.items()):
                if w is obj:
                    del self.sym.windows[idx]
                    removed = True
                    break

        if removed:
            if self.scene.selected_obj is obj:
                self.scene.selected_obj = None
            self.doc.commit("Delete")
        else:
            self.doc.abort()
        return removed

    def move_object(self, obj, dx: int, dy: int) -> bool:
        """Translate a shape, text, pin, or attribute window by `(dx, dy)` (undoable)."""
        dx, dy = int(dx), int(dy)
        if not (dx or dy):
            return False
        self.doc.begin()
        moved = False
        if isinstance(obj, Shape) and obj in self.sym.shapes:
            obj.coords = [
                c + (dx if i % 2 == 0 else dy) for i, c in enumerate(obj.coords)
            ]
            moved = True
        elif isinstance(obj, Text) and obj in self.sym.texts:
            obj.x += dx
            obj.y += dy
            moved = True
        elif isinstance(obj, Pin) and obj in self.sym.pins:
            obj.x += dx
            obj.y += dy
            moved = True
        elif isinstance(obj, WindowRef) and obj.index in self.sym.windows:
            w = self.sym.windows[obj.index]
            w.x += dx
            w.y += dy
            moved = True
        elif isinstance(obj, Window):
            obj.x += dx
            obj.y += dy
            moved = True

        if moved:
            self.doc.commit("Move")
        else:
            self.doc.abort()
        return moved

    # -- interactive dialog prompts
    def edit_attributes(self):
        dlg = SymbolAttributesDialog(self, self.sym)
        if dlg.exec() == QDialog.Accepted:
            stype, attrs = dlg.values()
            self.set_attributes(symbol_type=stype, **attrs)

    def prompt_add_pin(self, x: int, y: int):
        dlg = PinDialog(self, default_order=self.next_pin_order())
        if dlg.exec() == QDialog.Accepted:
            name, order, just, offset = dlg.values()
            if name:
                self.add_pin(x, y, name, order=order, justify=just, offset=offset)

    def prompt_edit_pin(self, pin: Pin):
        dlg = PinDialog(self, pin=pin)
        if dlg.exec() == QDialog.Accepted:
            name, order, just, offset = dlg.values()
            if name:
                self.doc.begin()
                pin.just = just
                pin.offset = offset
                pin.attrs["PinName"] = name
                pin.attrs["SpiceOrder"] = str(order)
                self.doc.commit("Edit Pin")

    def prompt_add_text(self, x: int, y: int):
        dlg = SymbolTextDialog(self)
        if dlg.exec() == QDialog.Accepted:
            text, just, size = dlg.values()
            if text:
                self.add_text(x, y, text, justify=just, size=size)

    def prompt_edit_text(self, text_obj: Text):
        dlg = SymbolTextDialog(self, text=text_obj)
        if dlg.exec() == QDialog.Accepted:
            text, just, size = dlg.values()
            if text:
                self.doc.begin()
                text_obj.text = text
                text_obj.just = just
                text_obj.size = size
                self.doc.commit("Edit Text")

    def prompt_add_window(self, x: int, y: int):
        dlg = AttributeWindowDialog(self)
        if dlg.exec() == QDialog.Accepted:
            idx, just, size = dlg.values()
            self.add_window(idx, x, y, justify=just, size=size)

    def prompt_edit_window(self, ref: WindowRef):
        dlg = AttributeWindowDialog(self, ref=ref)
        if dlg.exec() == QDialog.Accepted:
            idx, just, size = dlg.values()
            self.doc.begin()
            old = self.sym.windows.pop(ref.index, ref.window)
            self.sym.windows[idx] = Window(old.x, old.y, just, size)
            self.doc.commit("Edit Attribute Window")
