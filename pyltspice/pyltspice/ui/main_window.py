"""Main window: LTspice-style menus, toolbar and MDI area."""
import re
from pathlib import Path

import numpy as np

from PySide6.QtCore import QSettings, QSize, Qt, QThread, QTimer, Signal
from shiboken6 import isValid
from PySide6.QtGui import QAction, QFont, QImage, QKeySequence, QPainter
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QMainWindow, QMdiArea, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QTabBar,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import config
from ..model import asc
from ..model.netlist import generate_netlist
from ..sim import pltfile
from ..sim.rawfile import read_raw
from ..sim.runner import Cancelled, SimResult, Simulator
from ..sim.spicenum import fmt
from ..sim.vectors import lt_name
from . import dialogs, icons, shortcuts, tools
from .component_dialog import ComponentDialog
from .document import SchematicDocument
from .schematic_window import SchematicWindow
from .waveform import WaveformViewer

APP_NAME = "TuxSpice"
ANALYSES = (".tran", ".ac", ".dc", ".op", ".noise", ".tf", ".pz", ".disto")


class SimThread(QThread):
    done = Signal(object)

    def __init__(self, sim: Simulator):
        super().__init__()
        self.sim = sim

    def run(self):
        try:
            res = self.sim.run()
        except Cancelled:
            res = SimResult(errors=["Simulation halted"])
        except Exception as e:  # noqa: BLE001 - report anything to the user
            res = SimResult(errors=[str(e)])
        self.done.emit(res)


class PlotWindow(QWidget):
    """MDI child wrapping a WaveformViewer and linked to its schematic."""

    def __init__(self, viewer: WaveformViewer, source=None, slot=0):
        super().__init__()
        self.viewer = viewer
        self.source = source
        self.slot = slot              # several result sets of one run (e.g. .disto HD2/HD3)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(viewer)
        self.raw_path = None
        self.setAttribute(Qt.WA_DeleteOnClose)

    def closeEvent(self, ev):
        """Settings > Operation > Automatically delete .raw files."""
        from .settings_dialog import get
        if self.raw_path is not None and get("operation/delete_raw"):
            try:
                Path(self.raw_path).unlink(missing_ok=True)
            except OSError:
                pass
        super().closeEvent(ev)

    @property
    def title(self):
        return self.viewer.title

    def replace_viewer(self, viewer):
        old = self.viewer
        self.layout().replaceWidget(old, viewer)
        old.deleteLater()
        self.viewer = viewer


class TextWindow(QPlainTextEdit):
    def __init__(self, title, text, path=None):
        super().__init__()
        self.title = title
        self.path = path
        self.setPlainText(text)
        f = self.font()
        f.setFamily("Monospace")
        f.setStyleHint(f.StyleHint.TypeWriter)
        self.setFont(f)
        self.setAttribute(Qt.WA_DeleteOnClose)


class SimBanner(QFrame):
    """Non-intrusive, dismissible simulation feedback strip (clones, warnings, errors)."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self._kind = "info"
        self.setFrameShape(QFrame.NoFrame)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 8, 4)
        lay.setSpacing(8)
        self.badge = QLabel()
        self.badge.setStyleSheet("font-weight: bold;")
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.badge)
        lay.addWidget(self.msg, 1)
        self.problems_btn = QPushButton("Problems")
        self.problems_btn.setFlat(True)
        self.problems_btn.setCursor(Qt.PointingHandCursor)
        self.problems_btn.clicked.connect(self._open_problems)
        lay.addWidget(self.problems_btn)
        self.log_btn = QPushButton("View Log")
        self.log_btn.setFlat(True)
        self.log_btn.setCursor(Qt.PointingHandCursor)
        self.log_btn.clicked.connect(main.show_log)
        lay.addWidget(self.log_btn)
        self.close_btn = QPushButton("×")
        self.close_btn.setFlat(True)
        self.close_btn.setFixedWidth(24)
        self.close_btn.setToolTip("Dismiss")
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.hide)
        lay.addWidget(self.close_btn)
        self.hide()

    def _open_problems(self):
        self.main.problems.show()
        self.main.problems.raise_()

    def show_message(self, kind: str, badge: str, text: str, show_problems: bool = False):
        self._kind = kind
        self.badge.setText(badge)
        self.msg.setText(text)
        self.problems_btn.setVisible(show_problems)
        self.refresh_style()
        self.show()

    def refresh_style(self):
        from .appearance import is_dark
        dark = is_dark()
        styles = {
            "info": ("#17313d", "#2c6b84", "#d8f1fa", "#5ec4e8") if dark else
                    ("#e6f4fa", "#86c5df", "#0f3a4a", "#0d6e8f"),
            "warning": ("#3a2e14", "#8a6820", "#fcebc2", "#f5b83d") if dark else
                       ("#fff6db", "#e0b84c", "#4d3800", "#9a6b00"),
            "error": ("#3e1b1b", "#9e3b3b", "#ffd8d6", "#ff7b72") if dark else
                     ("#fdecea", "#e08585", "#5c1414", "#b71c1c"),
        }
        bg, border, fg, accent = styles.get(self._kind, styles["info"])
        self.setStyleSheet(
            f"SimBanner {{ background: {bg}; border-bottom: 1px solid {border}; }}"
            f"SimBanner QLabel {{ color: {fg}; background: transparent; }}"
            f"SimBanner QPushButton {{ color: {accent}; font-weight: bold; padding: 2px 6px;"
            f" border-radius: 3px; background: transparent; }}"
            f"SimBanner QPushButton:hover {{ background: rgba(128, 128, 128, 0.22); }}"
        )


class WelcomeOverlay(QFrame):
    """Quick-start card shown on the empty oscilloscope backdrop when no document is open."""

    def __init__(self, main, parent):
        super().__init__(parent)
        self.main = main
        self.setObjectName("welcome_overlay")
        self.setStyleSheet(
            "#welcome_overlay { background: rgba(8, 22, 30, 212); border: 1px solid rgba(90, 180, 215, 95);"
            " border-radius: 10px; }"
            "#welcome_overlay QLabel { color: #d7eef7; background: transparent; }"
            "#welcome_overlay QPushButton { color: #e8f7fc; background: rgba(36, 108, 138, 130);"
            " border: 1px solid rgba(95, 190, 225, 110); border-radius: 5px; padding: 7px 14px;"
            " font-weight: bold; }"
            "#welcome_overlay QPushButton:hover { background: rgba(48, 138, 175, 185); }"
            "#welcome_overlay QPushButton#recent_btn { text-align: left; font-weight: normal;"
            " background: transparent; border: 1px solid transparent; padding: 3px 8px; color: #a8d8eb; }"
            "#welcome_overlay QPushButton#recent_btn:hover { background: rgba(90, 180, 215, 45);"
            " color: #ffffff; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 20)
        lay.setSpacing(12)

        title = QLabel(f"<span style='font-size:20pt; font-weight:bold;'>{APP_NAME}</span>")
        title.setAlignment(Qt.AlignCenter)
        sub = QLabel("LTspice-compatible schematic capture & waveform viewer (ngspice)")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet("color: #96c7db; font-size: 9.5pt;")
        lay.addWidget(title)
        lay.addWidget(sub)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        for label, slot in (("New Schematic  (Ctrl+N)", main.new_schematic),
                            ("Open File...  (Ctrl+O)", main.open_dialog),
                            ("Open Examples...", main.open_examples)):
            b = QPushButton(label)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            btns.addWidget(b)
        lay.addLayout(btns)

        self.recent_header = QLabel("Recent files")
        self.recent_header.setStyleSheet("color: #7eb6cc; font-size: 9pt; font-weight: bold; margin-top: 4px;")
        lay.addWidget(self.recent_header)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(2)
        lay.addLayout(self.recent_box)

        keys = QLabel("<b>R</b> Resistor &nbsp;·&nbsp; <b>C</b> Capacitor &nbsp;·&nbsp; <b>L</b> Inductor"
                      " &nbsp;·&nbsp; <b>W</b> Wire &nbsp;·&nbsp; <b>G</b> GND &nbsp;·&nbsp; <b>P</b> Component"
                      " &nbsp;·&nbsp; <b>A</b> Analysis &nbsp;·&nbsp; <b>Alt+R</b> Run")
        keys.setAlignment(Qt.AlignCenter)
        keys.setStyleSheet("color: #88bdd1; font-size: 8.5pt; margin-top: 6px;")
        lay.addWidget(keys)

    def refresh_recent(self):
        while self.recent_box.count():
            item = self.recent_box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        files = [p for p in self.main._recent() if Path(p).exists()][:5]
        self.recent_header.setVisible(bool(files))
        for p in files:
            btn = QPushButton(f"{Path(p).name}   —   {Path(p).parent}")
            btn.setObjectName("recent_btn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(p)
            btn.clicked.connect(lambda _=False, path=p: self.main.open_file(path))
            self.recent_box.addWidget(btn)
        self.adjustSize()


class ScopeMdiArea(QMdiArea):
    """MDI area whose empty background looks like LTspice's default 'Oscilloscope' backdrop:
    dark blue-black with faint glowing traces (drawn here, not copied)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.welcome: WelcomeOverlay | None = None

    def set_welcome(self, overlay: WelcomeOverlay):
        self.welcome = overlay
        self._position_welcome()

    def _position_welcome(self):
        if self.welcome is None:
            return
        self.welcome.adjustSize()
        vp = self.viewport().rect()
        x = max(12, (vp.width() - self.welcome.width()) // 2)
        y = max(12, (vp.height() - self.welcome.height()) // 2)
        self.welcome.move(x, y)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._position_welcome()

    def paintEvent(self, ev):
        from PySide6.QtGui import QLinearGradient, QPainterPath, QPen, QColor
        import math
        from .settings_dialog import get
        p = QPainter(self.viewport())
        r = self.viewport().rect()
        bg = get("operation/background")
        if bg == "None":
            p.fillRect(r, QColor("#808080"))
            return
        if bg.startswith("User"):
            img = QImage(str(config.user_background()))
            if not img.isNull():
                p.drawImage(r, img)
                return
        g = QLinearGradient(0, 0, r.width(), r.height())
        g.setColorAt(0, QColor("#030a10"))
        g.setColorAt(1, QColor("#0b2734"))
        p.fillRect(r, g)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = max(r.width(), 1), max(r.height(), 1)
        for k, (amp, per, ph, y0) in enumerate(((0.28, 0.9, 0.0, 0.62), (0.18, 0.55, 1.3, 0.70),
                                                  (0.35, 1.4, 2.4, 0.55))):
            path = QPainterPath()
            for i in range(0, w + 8, 8):
                y = h * (y0 + amp * math.sin(i / w * 2 * math.pi / per + ph) * (0.6 + 0.4 * i / w))
                path.moveTo(i, y) if i == 0 else path.lineTo(i, y)
            for width, alpha in ((14, 18), (6, 40), (2, 110)):
                pen = QPen(QColor(40, 150, 190, alpha))
                pen.setWidthF(width)
                p.setPen(pen)
                p.drawPath(path)
        p.end()


class ElidedLabel(QLabel):
    """Single-line status label that elides on the right without forcing horizontal resize."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)

    def paintEvent(self, ev):
        p = QPainter(self)
        r = self.contentsRect()
        elided = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, r.width())
        self.style().drawItemText(
            p, r, int(self.alignment()) | Qt.TextSingleLine,
            self.palette(), self.isEnabled(), elided, self.foregroundRole(),
        )
        p.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("pyltspice", "pyltspice")
        self.cursors = icons.make_cursors()
        self.setWindowTitle(APP_NAME)
        self.mdi = ScopeMdiArea()
        self.mdi.setViewMode(QMdiArea.SubWindowView)
        self.mdi.setDocumentMode(True)
        self.mdi.subWindowActivated.connect(self._update_actions)
        QApplication.clipboard().dataChanged.connect(self._update_actions)
        # LTspice shows a strip of window tabs above the MDI area (View > Window Tabs)
        self.tabs = QTabBar()
        self.tabs.setDocumentMode(True)
        self.tabs.setExpanding(False)
        self.tabs.setTabsClosable(False)
        self.tabs.setIconSize(QSize(16, 16))
        self.tabs.currentChanged.connect(self._tab_clicked)
        self._tab_subs = []
        self._syncing_tabs = False
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.tabs)
        self.sim_banner = SimBanner(self)
        cl.addWidget(self.sim_banner)
        cl.addWidget(self.mdi, 1)
        self.setCentralWidget(central)
        self.welcome = WelcomeOverlay(self, self.mdi.viewport())
        self.mdi.set_welcome(self.welcome)
        self.sim_thread = None
        self.sim_owner = None
        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(250)
        self._sim_timer.timeout.connect(self._tick_sim_status)
        self.untitled = 0
        self.floating = []             # windows popped out with Float Window
        self.line_style = 0            # Edit > Draw > Line Style for new graphics
        self.actions = {}
        from .appearance import is_dark
        self._dark_icons = is_dark()   # icons are drawn for this; redrawn when it flips
        from . import render
        from .settings_dialog import get
        render.set_font_settings(get("drafting/font"), get("drafting/font_bold"), get("drafting/font_size"),
                                 get("drafting/pen_thickness"))
        self._apply_search_paths()
        from .autosave import Autosaver
        self.autosaver = Autosaver(self)
        self._build_actions()
        shortcuts.apply_saved(self.actions)
        self._build_menus()
        self._build_toolbar()
        from .problems import ProblemsDock
        self.problems = ProblemsDock(self)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.problems)
        self.problems.hide()
        self.problems.visibilityChanged.connect(self.actions["view_problems"].setChecked)
        self.status_label = ElidedLabel()
        self._status_normal_font = QFont(self.status_label.font())
        self._status_normal_font.setBold(True)              # LTspice's status bar text is bold
        self._status_normal_font.setPointSizeF(self._status_normal_font.pointSizeF() * 1.15)
        self._status_hover_font = QFont(self.status_label.font())
        self._status_hover_font.setBold(False)
        self.status_label.setFont(self._status_normal_font)
        self._status_base = ""
        self._hover_active = False
        self._hover_owner = None
        self.statusBar().addWidget(self.status_label, 1)
        self.sim_progress = QProgressBar()
        self.sim_progress.setRange(0, 0)
        self.sim_progress.setFixedWidth(120)
        self.sim_progress.setFixedHeight(14)
        self.sim_progress.setTextVisible(False)
        self.sim_progress.hide()
        self.sim_halt_btn = QPushButton("Halt")
        self.sim_halt_btn.setFlat(True)
        self.sim_halt_btn.setCursor(Qt.PointingHandCursor)
        self.sim_halt_btn.setToolTip("Stop the running simulation (Ctrl+H)")
        self.sim_halt_btn.clicked.connect(self.halt_simulation)
        self.sim_halt_btn.hide()
        self.coord_label = QLabel()
        self.coord_label.setContentsMargins(6, 0, 6, 0)
        self.coord_label.hide()
        self.statusBar().addPermanentWidget(self.sim_progress)
        self.statusBar().addPermanentWidget(self.sim_halt_btn)
        self.statusBar().addPermanentWidget(self.coord_label)
        self.tabs.setVisible(self.actions["view_tabs"].isChecked())
        self.welcome.refresh_recent()
        self.resize(1280, 860)
        self.setAcceptDrops(True)
        geo = self.settings.value("main/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self._update_actions()

    def settings_bool(self, key, default=False):
        v = self.settings.value(key, default)
        return v in (True, "true", "1", 1)

    # ------------------------------------------------------------ actions
    def _act(self, key, text, slot, shortcut=None, icon=None, checkable=False, tip=None, on="any"):
        """on: where the command is enabled: 'any', 'doc' (some window), 'sch' (schematic active),
        'plot' (waveform active), 'never' (not implemented in TuxSpice). Commands that share a key
        (A is Configure Analysis in a schematic, Add Trace in a plot, as in LTspice) are never
        enabled together, so the key is never ambiguous."""
        a = QAction(text, self)
        seqs = (shortcut if isinstance(shortcut, (list, tuple)) else [shortcut]) if shortcut else []
        a.default_keys = [QKeySequence(s).toString() for s in seqs]
        if seqs:
            a.setShortcuts([QKeySequence(s) for s in seqs])
        a.setShortcutContext(Qt.WindowShortcut)
        a.icon_name = icon if icon and icon in icons.ICONS else None
        if a.icon_name:
            a.setIcon(icons.icon(icon))
        a.setCheckable(checkable)
        base_tip = tip or text.split("\t")[0].replace("&", "")
        if a.default_keys and f"({a.default_keys[0]})" not in base_tip:
            a.setToolTip(f"{base_tip} ({a.default_keys[0]})")
        else:
            a.setToolTip(base_tip)
        if on == "never":
            a.setStatusTip(tip or "Not implemented in TuxSpice yet")
        if slot is not None:
            a.triggered.connect(slot)
        a.on = on
        self.actions[key] = a
        return a

    def _alias(self, key, target, text):
        """A right-click menu entry worded differently from the menu bar's (no own shortcut)."""
        t = self.actions[target]
        keys = t.shortcuts()
        a = QAction(text + (f"\t{keys[0].toString()}" if keys else ""), self)
        a.setIcon(t.icon())
        a.triggered.connect(t.trigger)
        a.on = t.on
        a.alias_of = target
        self.actions[key] = a
        return a

    def _build_actions(self):
        # Texts, icons, default keys and grouping follow LTspice 26's menus and its "new" default
        # shortcuts (observed under Wine). F-key aliases from LTspice XVII are kept as secondary keys.
        A = self._act
        sw = self.schematic
        pv = self._plot_viewer
        # File
        A("file_new", "&New Schematic", self.new_schematic, "Ctrl+N", "new", tip="Start drafting a new schematic")
        A("file_new_symbol", "New Symbol", self.new_symbol, None, "new_symbol",
          tip="Create a new blank symbol (.asy)")
        A("file_new_lib_inductor", "Inductor", None, None, on="never",
          tip="Inductor libraries are not implemented in TuxSpice yet")
        A("file_open", "&Open...", self.open_dialog, "Ctrl+O", "open", tip="Open an existing document")
        A("file_examples", "Open E&xamples...", self.open_examples, None, "examples")
        A("file_close", "&Close", self.close_active, "Ctrl+W", "close", on="doc")
        A("file_save", "&Save", self.save, "Ctrl+S", "save", tip="Save the active document", on="saveable")
        A("file_save_as", "Save &As...", self.save_as, "Ctrl+Shift+S", "save_as", on="saveable")
        A("file_save_all", "Save A&ll", self.save_all)
        A("file_print", "&Print...", self.print_active, "Ctrl+P", "print", tip="Print the active document", on="doc")
        A("file_print_preview", "Print Pre&view", self.print_preview, None, "print_preview", on="doc")
        A("file_print_setup", "Print Se&tup...", self.print_setup, None, "print_setup")
        A("file_print_mono", "Print &Monochrome", self._set_print_mono, checkable=True)
        self.actions["file_print_mono"].setChecked(self.settings_bool("print/monochrome", True))
        A("file_export", "Export as Image...", self.export_image, on="sch")
        A("file_export_data", "&Export data as text", self.export_waveform_data, None, "export", on="plot")
        A("file_export_plot", "Export Plot (PNG, SVG, CSV)...", self.export_plot, None, "export", on="plot",
          tip="High-resolution or report-style image, or CSV of every trace and .step run (TuxSpice)")
        A("file_exec_meas", "Execute .MEAS Script", self.execute_meas_script, None, "meas", on="plot")
        A("file_fast_access", "Convert to Fast Access", None, None, "fast_access", on="never",
          tip="TuxSpice has no Fast Access file format")
        A("file_exit", "E&xit", self.close)
        # Edit (LTspice 26 default keys)
        A("edit_undo", "Und&o", lambda: self._undo(True), ["Ctrl+Z", "F9"], "undo", tip="Undo last edit.", on="sch")
        A("edit_redo", "&Redo", lambda: self._undo(False), ["Ctrl+Shift+Z", "Shift+F9", "Ctrl+Y"], "redo",
          tip="Re-do last undo.", on="sch")
        A("edit_text", "&Text", lambda: sw() and sw().place_text(False), "T", "text", tip="Annotate with text.",
          on="sch")
        A("edit_directive", "&SPICE Directive", lambda: sw() and sw().place_text(True), ".", "directive",
          tip="Place a SPICE directive on the schematic", on="sch")
        A("sim_edit_cmd", "Configure SPICE &Analysis", self.edit_sim_command, "A", "analysis",
          tip="Enter or Edit the SPICE analysis command", on="sch")
        A("edit_resistor", "Resistor", lambda: sw() and sw().place_symbol("res"), "R", "resistor",
          tip="Place a new Resistor on the schematic.", on="sch")
        A("edit_capacitor", "Capacitor", lambda: sw() and sw().place_symbol("cap"), "C", "capacitor",
          tip="Place a new Capacitor on the schematic.", on="sch")
        A("edit_inductor", "Inductor", lambda: sw() and sw().place_symbol("ind"), "L", "inductor",
          tip="Place a new Inductor on the schematic.", on="sch")
        A("edit_diode", "Diode", lambda: sw() and sw().place_symbol("diode"), "D", "diode",
          tip="Place a new Diode on the schematic.", on="sch")
        A("edit_voltage", "&Voltage Source", lambda: sw() and sw().place_symbol("voltage"), "V", "voltage",
          tip="Place a voltage source on the schematic.", on="sch")
        A("edit_current", "C&urrent Source", lambda: sw() and sw().place_symbol("current"), "I", "current",
          tip="Place a current source on the schematic.", on="sch")
        A("edit_component", "&Component", self.pick_component, ["P", "F2"], "component",
          tip="Place a new component on the schematic.", on="sch")
        A("edit_import_model", "Place SPICE Model from File...", self.import_model, None, "component", on="sch",
          tip="Place a part from a vendor .lib/.sub/.mod file; TuxSpice draws its symbol (TuxSpice)")
        A("edit_rotate", "&Rotate", lambda: sw() and sw().rotate_or_mirror(False), "Ctrl+R", "rotate",
          tip="Rotate the selected items.", on="sch")
        A("edit_mirror", "&Mirror", lambda: sw() and sw().rotate_or_mirror(True), "Ctrl+E", "mirror",
          tip="Mirror the selected items.", on="sch")
        A("edit_wire", "Draw &Wire", lambda: sw() and sw().start_wire(), ["W", "F3"], "wire", tip="Draft wires.",
          on="sch")
        A("edit_label", "Label &Net", lambda: sw() and sw().place_label(), ["N", "F4"], "label", tip="Label a node.",
          on="sch")
        A("edit_ground", "Place &GND", lambda: sw() and sw().place_ground(), "G", "ground",
          tip="Place a GND symbol on the schematic.", on="sch")
        A("edit_bustap", "Place &BUS tap", None, "B", "bustap", on="never",
          tip="Buses are not implemented in TuxSpice yet")
        A("edit_delete", "&Delete\tBackspace or Del", lambda: sw() and sw().start_delete(), ["Backspace", "Del", "F5"], "delete",
          tip="Delete Mode", on="sch")
        A("edit_duplicate", "D&uplicate", lambda: sw() and sw().start_move("duplicate"), ["Ctrl+C", "F6"],
          "duplicate", tip="Duplicate Mode", on="sch")
        A("edit_move", "&Move", lambda: sw() and sw().start_move("move"), ["M", "F7"], "move",
          tip="Move a section.", on="sch")
        A("edit_drag", "&Stretch", lambda: sw() and sw().start_move("drag"), ["S", "F8"], "drag",
          tip="Stretch a section.", on="sch")
        A("edit_paste", "&Paste", lambda: sw() and sw().start_paste(), "Ctrl+V", "paste", on="paste",
          tip="Paste what Duplicate picked, in this or another schematic.")
        for kind, label, ic in (("LINE", "Line", "line"), ("RECTANGLE", "Rectangle", "rectangle"),
                                ("CIRCLE", "Ellipse", "ellipse"), ("ARC", "Arc", "arc")):
            A(f"draw_{kind.lower()}", label, lambda _=False, k=kind: sw() and sw().start_draw(k), None, ic, on="sch")
        from PySide6.QtGui import QActionGroup
        grp = QActionGroup(self)
        for i, name in enumerate(("Solid", "Dash", "Dot", "Dash Dot", "Dash Dot Dot")):
            a = A(f"style_{i}", name, lambda _=False, i=i: self._set_line_style(i), checkable=True)
            grp.addAction(a)
        self.actions["style_0"].setChecked(True)
        A("edit_dataflag", ".op Data Label", lambda: sw() and sw().place_data_flag(), None, "dataflag", on="sch")
        A("edit_find", "Search", self.find_text, "Ctrl+F", "find", tip="Search for text string in deck", on="sch")
        # Hierarchy
        A("hier_symbol", "Open or Generate this Sheet's &Symbol", self.open_sheet_symbol, None, "component",
          on="sch")
        A("hier_new_symbol", "Create a &New Blank Symbol", self.new_sheet_symbol, None, "new_symbol", on="sch",
          tip="Create a symbol (.asy) for this schematic sheet")
        A("hier_new_sheet", "Create a New Blank S&heet", self.new_schematic, None, "blank_sheet", on="sch")
        A("hier_subckt", "Generate Sub&ckt Netlist", self.generate_subckt, None, "netlist", on="sch")
        # View
        A("view_zoom_area", "Zoom &Area", self._zoom_area, "Z", "zoom_in", tip="Drag a box and zoom in", on="doc")
        A("view_zoom_back", "Zoom &Back", self._zoom_back, ["Shift+Z", "Ctrl+B"], "zoom_out",
          tip="Zoom back two fold", on="doc")
        A("view_fit", "Zoom to &Fit", self.zoom_fit, "Space", "zoom_fit", tip="Zoom the full extent is visible",
          on="doc")
        A("view_zoom_in", "Zoom &In", lambda: self._zoom(1.5), "Ctrl+=", on="sch")
        A("view_zoom_out", "Zoom &Out", lambda: self._zoom(1 / 1.5), "Ctrl+-", on="sch")
        A("view_recenter", "Recenter", self.recenter, None, "recenter", on="doc")
        A("view_grid", "Show Grid", self.toggle_grid, "Ctrl+G", "check", checkable=True, on="sch")
        A("view_unconnected", "Mark Unconn. Pins", self.toggle_unconnected, "Ctrl+U", "check", checkable=True,
          on="sch")
        A("view_anchors", "Mark Anchors", self.toggle_anchors, "Ctrl+A", "check", checkable=True, on="sch")
        from .settings_dialog import get
        self.actions["view_unconnected"].setChecked(get("drafting/mark_unconnected"))
        self.actions["view_grid"].setChecked(get("view/grid"))
        self.actions["view_anchors"].setChecked(get("view/mark_anchors"))
        A("bom_show", "Show on Schematic", self.bom_on_schematic, None, "check", on="sch")
        A("bom_paste", "Paste to clipboard", self.bom_to_clipboard, on="sch")
        A("eff_show", "Show on Schematic", None, None, "check", on="never",
          tip="The efficiency report is not implemented in TuxSpice yet")
        A("eff_paste", "Paste to clipboard", None, on="never",
          tip="The efficiency report is not implemented in TuxSpice yet")
        A("view_netlist", "Update and View SPICE &Netlist", self.show_netlist, None, "view_netlist", on="sch")
        A("view_bom", "&Bill of Materials", self.show_bom, None, "bom", on="sch")
        A("view_log", "SPICE Output &Log", self.show_log, "Ctrl+L", "log", on="doc")
        A("view_fft", "FFT", self.show_fft, None, "fft", on="plot")
        A("view_probe_ref", "Set Probe Reference", self.set_probe_reference, None, "probe_ref", on="sch")
        A("view_opflags", "Show .op Data Flags", self.toggle_op_flags, None, "check", checkable=True, on="sch")
        self.actions["view_opflags"].setChecked(True)
        A("march_restart", "(Re-)Start", None, on="never",
          tip="Marching waveforms are not implemented: plots appear when ngspice finishes")
        A("march_pause", "Pause", None, on="never",
          tip="Marching waveforms are not implemented: plots appear when ngspice finishes")
        A("view_toolbar", "&Toolbar", lambda on: self.toolbar.setVisible(on), None, "check", checkable=True)
        A("view_statusbar", "&Status Bar", lambda on: self.statusBar().setVisible(on), None, "check",
          checkable=True)
        A("view_tabs", "Window Tabs", self.toggle_tabs, None, "check", checkable=True)
        for k in ("view_toolbar", "view_statusbar"):
            self.actions[k].setChecked(True)
        self.actions["view_tabs"].setChecked(self.settings_bool("view/window_tabs", True))
        # Plot Settings (waveform window); keys shared with schematic commands are swapped in
        # by enabling one or the other, as LTspice does
        A("sim_add_trace", "&Visible Traces", self.add_traces, None, "waves",
          tip="Select which traces are visible / Open the waveform viewer")
        A("plot_add_trace", "Add &trace", self.add_traces, "A", "add_trace", on="plot")
        A("plot_delete_traces", "&Delete Traces\tBackspace or Del", lambda: pv() and pv().start_delete_mode(),
          ["Backspace", "Del"], "delete", on="plot")
        A("plot_select_steps", "Select Steps", lambda: pv() and pv().select_steps_dialog(), "Shift+S",
          "select_steps", on="plot")
        A("plot_cursor", "Place &Cursor on Active Trace", lambda: pv() and pv().place_cursor(), "C", "cursor",
          on="plot")
        A("plot_clear_cursors", "Clear All Cursors\tShift+C or Esc", lambda: pv() and pv().clear_cursors(), ["Shift+C", "Esc"],
          "clear_cursors", on="plot")
        A("plot_redraw", "Redraw", lambda: pv() and pv().redraw(), "F5", "redraw", on="plot")
        A("plot_pane_above", "Add &Plot Pane Above Active Pane", lambda: pv() and pv().add_pane_at(above=True),
          "P", "pane_above", on="plot")
        A("plot_pane_below", "Add Plot Pane &Below Active Pane", lambda: pv() and pv().add_pane_at(above=False),
          "B", "pane_below", on="plot")
        A("plot_pane_up", "&Move Active Pane Up", lambda: pv() and pv().move_active_pane(-1), "U", "pane_up",
          on="plot")
        A("plot_pane_down", "Move Active Pane Do&wn", lambda: pv() and pv().move_active_pane(1), "D",
          "pane_down", on="plot")
        A("plot_pane_delete", "Delete Active Pane", lambda: pv() and pv().delete_pane(pv().active), None,
          "pane_delete", on="plot")
        A("plot_sync_x", "Sync. &Horiz. Axes", lambda on: pv() and pv().set_sync_x(on), None, "check",
          checkable=True, on="plot")
        A("plot_grid", "&Grid", lambda on: pv() and pv().set_grid(on), "Ctrl+G", "check", checkable=True,
          on="plot")
        A("plot_reset_colors", "Reset Colors", lambda: pv() and pv().reset_colors(), None, "colors_reset",
          on="plot")
        A("plot_mark_points", "Mark &Data Points", lambda on: pv() and pv().set_mark_points(on), None, "check",
          checkable=True, on="plot")
        A("eye_setup", "Setup Eye Diagram...", None, on="never",
          tip="Eye diagrams are not implemented in TuxSpice yet")
        A("plot_undo", "Und&o", lambda: pv() and pv().undo(), "Ctrl+Z", "undo", on="plot")
        A("plot_redo", "&Redo", lambda: pv() and pv().redo(), "Ctrl+Shift+Z", "redo", on="plot")
        A("plot_autorange", "Autorange &Y-axis", lambda: pv() and pv().autorange(), "Ctrl+Y", "autorange",
          tip="Autorange vertical scale(s)", on="plot")
        A("plot_manual_limits", "&Manual Limits", lambda: pv() and pv().manual_limits_dialog(), None,
          "manual_limits", on="plot")
        A("plot_autoranging", "&Autoranging", lambda on: pv() and setattr(pv(), "autoranging", on), None,
          "check", checkable=True, on="plot")
        A("notes_cursor_pos", "Cursor Position", lambda: pv() and pv().annotate_cursor(), "L", "cursor_pos",
          on="plot")
        A("notes_pm", "Annotate Phase Margin", lambda: pv() and pv().annotate_margin("pm"), on="plot",
          tip="Mark the phase margin at each AC trace's 0 dB crossing (active pane).")
        A("notes_gm", "Annotate Gain Margin", lambda: pv() and pv().annotate_margin("gm"), on="plot",
          tip="Mark the gain margin at each AC trace's -180° phase crossing (active pane).")
        A("notes_steps", "Annotate Steps", lambda: pv() and pv().annotate_steps(), on="plot",
          tip="Label each .step run's curve in the active pane.")
        A("notes_nyquist", "Draw Nyquist Unit Circle", None, on="never", tip="Not implemented in TuxSpice yet")
        for key, text, kind, keyseq, ic in (("notes_text", "Text", "text", "T", "text"),
                                           ("notes_arrow", "Arrow", "arrow", None, "arrow"),
                                           ("notes_line", "Line", "line", "I", "line"),
                                           ("notes_rect", "Rectangle", "rect", "R", "rectangle"),
                                           ("notes_ellipse", "Ellipse", "ellipse", None, "ellipse")):
            A(key, text, lambda _=False, k=kind: pv() and pv().start_annotation(k), keyseq, ic, on="plot")
        A("notes_style", "Line Style/Color", lambda: pv() and pv().annotation_style_dialog(), None, "line_style",
          on="plot")
        A("plot_save", "Save Plot Settings", lambda: self.save_plot_settings(), "Ctrl+S", "save", on="plot")
        A("plot_save_as", "Save Plot Settings &As...", lambda: self.save_plot_settings(ask=True), "Ctrl+Shift+S",
          "save_as", on="plot")
        A("plot_open", "Open Plot Settings File...", self.open_plot_settings, "O", "open", on="plot")
        A("plot_reload", "Reload Plot Settings", self.reload_plot_settings, "Ctrl+Space", "reload", on="plot")
        A("plot_defs", "Edit Plot Defs File", self.open_plot_defs, None, "plot_defs")
        A("plot_add_pane", "Add &Plot Pane", lambda: pv() and pv().add_pane(), on="plot")
        # TuxSpice extras in waveform windows
        A("plot_meas_panel", "Measurements Panel", lambda on: self._side_panel(meas=on), None, "check",
          checkable=True, on="plot", tip="Rise time, overshoot, frequency, -3 dB, margins... of a trace "
                                         "over the range on screen (TuxSpice)")
        A("plot_step_legend", "Step Legend", lambda on: self._side_panel(legend=on), None, "check",
          checkable=True, on="plot", tip="List the .step runs with their parameter values (TuxSpice)")
        A("plot_histogram", "Histogram of .meas Results...", self.meas_histogram, None, None, on="plot",
          tip="Distribution of a .meas result over the .step / Monte Carlo runs (TuxSpice)")
        # Simulate
        A("sim_run", "&Run/Pause", self.run_simulation, "Alt+R", "run", tip="Run/Pause LTspice-compatible simulation")
        A("sim_halt", "S&top", self.halt_simulation, "Alt+S", "halt", tip="Stop the current simulation right now")
        A("sim_clear", "Clear Waveforms", self.clear_waveforms, "0", "clear_waves", on="sch")
        A("sim_check", "Check Circuit", self.check_circuit, None, None, on="sch",
          tip="Look for mistakes before simulating (TuxSpice)")
        A("view_problems", "Problems Panel", lambda on: self.problems.setVisible(on), None, "check",
          checkable=True, tip="Circuit check results and explained simulation errors (TuxSpice)")
        A("eff_start", "Mark Start", None, on="never", tip="Efficiency calculation is not implemented in TuxSpice yet")
        A("eff_end", "Mark End", None, on="never", tip="Efficiency calculation is not implemented in TuxSpice yet")
        # Tools
        A("tools_settings", "&Settings", self.open_settings, None, "settings",
          tip="Access simulation and operation options")
        A("tools_colors", "&Color Preferences", self.color_prefs, None, "colors")
        A("tools_copy_bitmap", "Copy bitmap to Clipboard", self.copy_bitmap, None, "copy_bitmap", on="sch")
        A("tools_copy_graph", "Copy Graph Image to Clipboard", self.copy_bitmap, None, "copy_bitmap", on="plot")
        A("tools_write_image", "Write image to .svg file", self.write_image, None, "write_image", on="doc")
        A("tools_export_netlist", "Export Netlist", self.export_pcb_netlist, None, "export", on="sch")
        A("tools_ai", "Configure Third-Party AI Assistants...", self.configure_ai, None, "ai",
          tip="Let AI assistants read, edit and simulate designs through MCP")
        # Window
        A("win_tile_h", "Tile &Horizontally", self.tile_horizontal, None, "tile_h",
          tip="Arrange windows as non-overlapping horizontal tiles", on="doc")
        A("win_tile_v", "Tile &Vertically", self.tile_vertical, None, "tile_v",
          tip="Arrange windows as non-overlapping vertical tiles", on="doc")
        A("win_cascade", "&Cascade", self.mdi.cascadeSubWindows, None, "cascade",
          tip="Arrange windows so they overlap", on="doc")
        A("win_close_all", "Close &Everything", self.close_everything, None, "close_all", on="doc")
        A("win_arrange", "&Arrange Icons", self.arrange_icons, None, "arrange", on="doc")
        A("win_float", "Float Window", self.float_window, None, "check", checkable=True, on="doc")
        # Help
        A("help_topics", "TuxSpice &Help", self.open_help, "F1", "help")
        A("help_shortcuts", "Keyboard Shortcut Cheat Sheet", self.show_shortcuts, None, "keyboard")
        A("help_edit_shortcuts", "&Edit Keyboard Shortcuts...", self.edit_shortcuts)
        A("help_changelog", "Show LTspice Change Log", lambda: self._show_help_text("LTspiceChangeLog.txt"),
          None, "ltspice_log")
        A("help_model_changelog", "Show Model Change Log", lambda: self._show_help_text("ChangeLog.txt"),
          None, "model_log")
        A("help_about", "&About TuxSpice", self.about, None, "about")
        # right-click menu wordings
        al = self._alias
        al("ctx_comment", "edit_text", "Comment Text")
        al("ctx_copy_image", "tools_copy_bitmap", "Copy Image to Clipboard")
        al("ctx_copy_graph", "tools_copy_graph", "Copy Image to Clipboard")
        al("ctx_plot_defs", "plot_defs", "Plot Defs File")
        al("ctx_add_traces", "plot_add_trace", "Add Traces")
        al("ctx_pane_above", "plot_pane_above", "Add Plot Pane Above")
        al("ctx_pane_below", "plot_pane_below", "Add Plot Pane Below")
        al("ctx_pane_up", "plot_pane_up", "Move Plot Pane Up")
        al("ctx_pane_down", "plot_pane_down", "Move Plot Pane Down")
        al("ctx_pane_delete", "plot_pane_delete", "Delete this Pane")
        al("ctx_waveform_settings", "tools_settings", "Waveform Settings")
        self.actions["ctx_waveform_settings"].triggered.disconnect()
        self.actions["ctx_waveform_settings"].triggered.connect(lambda: self.open_settings("Waveforms"))
        for key, text, mode, keyseq, ic, tip in (
                ("ctx_plot_move", "Move", "note_move", "M", "move", "Move an annotation."),
                ("ctx_plot_stretch", "Stretch", "note_stretch", "S", "drag",
                 "Drag one end or corner of an annotation."),
                ("ctx_plot_duplicate", "Duplicate", "note_dup", "Ctrl+C", "duplicate", "Copy an annotation.")):
            A(key, text, lambda _=False, m=mode: pv() and pv().start_note_edit(m), keyseq, ic, tip=tip, on="plot")

    def _build_menus(self):
        from . import menus
        mb = self.menuBar()
        self.recent_menus = []
        self.menu_sets = {}
        self._dynamic = []
        for kind, layout in (("empty", menus.EMPTY_MENUS), ("schematic", menus.SCHEMATIC_MENUS),
                             ("waveform", menus.WAVEFORM_MENUS)):
            top = []
            for title, entries in layout:
                m = mb.addMenu(title)
                top.append(m)
                m.aboutToShow.connect(self._update_actions)
                self._fill_menu(m, entries)
            self.menu_sets[kind] = top
        self.recent_menu = self.recent_menus[0] if self.recent_menus else None
        self._show_menus("empty")

    def _fill_menu(self, m, entries):
        """Menus holding the recent files or the window list are rebuilt each time they open."""
        from . import menus
        menus.build(m, entries, self.actions, self._special_entry)
        if any(e in ("@recent", "@windows") for e in entries if isinstance(e, str)):
            m.aboutToShow.connect(lambda m=m, e=entries: (m.clear(), menus.build(m, e, self.actions,
                                                                                    self._special_entry)))
            self.recent_menus.append(m)

    def _special_entry(self, name, menu):
        if name == "@recent":
            for i, p in enumerate(self._recent()[:8]):
                short = p if len(p) <= 48 else "..." + p[-45:]
                a = menu.addAction(icons.icon("schematic_doc" if p.lower().endswith(".asc") else "waveform_doc"),
                                   short, lambda p=p: self.open_file(p))
                a.setToolTip(p)
        elif name == "@windows":
            active = self.mdi.activeSubWindow()
            for i, sub in enumerate(self.mdi.subWindowList(), 1):
                w = sub.widget()
                a = menu.addAction(f"&{i} {getattr(w, 'title', sub.windowTitle())}",
                                   lambda s=sub: self.mdi.setActiveSubWindow(s))
                a.setCheckable(True)
                a.setChecked(sub is active)

    def _refresh_recent(self):
        pass                       # recent files are listed when the menu opens

    def _show_menus(self, kind):
        for k, menus_ in self.menu_sets.items():
            for m in menus_:
                m.menuAction().setVisible(k == kind)

    def context_menu(self, kind, global_pos, extra_top=None):
        """Right-click menu of a schematic or waveform window (LTspice 26 layout)."""
        from PySide6.QtWidgets import QMenu
        from . import menus
        m = QMenu(self)
        if extra_top:
            for text, cb in extra_top:
                m.addAction(text, cb)
            m.addSeparator()
        menus.build(m, menus.SCHEMATIC_CONTEXT if kind == "schematic" else menus.WAVEFORM_CONTEXT,
                    self.actions)
        self._update_actions()
        m.exec(global_pos)

    def _build_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setObjectName("main_toolbar")
        tb.setMovable(True)                # LTspice's toolbar sits in a rebar with a gripper
        self.toolbar = tb
        self.apply_toolbar_size()
        # same buttons, same order as LTspice 26
        for k in ["tools_settings", "file_new", "file_open", "file_save", "file_print", "sim_edit_cmd",
                  "sim_run", "sim_halt", "win_tile_v", "win_tile_h", "win_cascade", "view_zoom_area",
                  "view_zoom_back", "view_fit", "plot_autorange", "sim_add_trace", "edit_wire", "edit_ground",
                  "edit_voltage", "edit_resistor", "edit_capacitor", "edit_inductor", "edit_diode",
                  "edit_component", "edit_label", "edit_text", "edit_directive", "edit_delete",
                  "edit_duplicate", "edit_move", "edit_drag", "edit_rotate", "edit_mirror", "edit_undo",
                  "edit_redo", "edit_find"]:
            a = self.actions[k]
            keys = a.shortcuts()
            tip = a.toolTip().split(" (")[0]
            # toolbar tooltips read "Name (key)" and the status bar shows the long description
            a.setStatusTip(tip)
            a.setToolTip(a.text().split("\t")[0].replace("&", "") + (f" ({keys[0].toString()})" if keys else ""))
            tb.addAction(a)

    def apply_toolbar_size(self):
        """Settings > Operation > Toolbar icon size. Default: 28 px icons on a 34 px pitch."""
        from .settings_dialog import get
        px = {"Small": 20, "Large": 36}.get(get("operation/toolbar_size"), 28)
        self.toolbar.setIconSize(QSize(px, px))
        from .appearance import toolbar_css
        self.toolbar.setStyleSheet(toolbar_css())

    def _update_actions(self, *_):
        sw = self.schematic()
        symw = self.symbol_window()
        w = self.active_widget()
        on_plot = isinstance(w, PlotWindow)
        state = {"any": True, "doc": w is not None, "sch": sw is not None,
                 "saveable": sw is not None or symw is not None,
                 "plot": on_plot, "never": False,
                 "paste": sw is not None and tools.clipboard_has_objects()}
        for k, a in self.actions.items():
            a.setEnabled(state.get(getattr(a, "on", "any"), True))
        pv = w.viewer if on_plot else None
        if pv is not None:
            for k, val in (("plot_grid", pv.show_grid), ("plot_sync_x", pv.sync_x),
                           ("plot_mark_points", pv.mark_points), ("plot_autoranging", pv.autoranging)):
                self.actions[k].setChecked(val)
            self.actions["plot_pane_delete"].setEnabled(len(pv.panes) > 1)
            self.actions["plot_pane_up"].setEnabled(pv.panes.index(pv.active) > 0 if pv.active in pv.panes else False)
            self.actions["plot_pane_down"].setEnabled(pv.active in pv.panes and pv.panes.index(pv.active) <
                                                      len(pv.panes) - 1)
            self.actions["plot_select_steps"].setEnabled(len(pv.steps()) > 1)
            self.actions["plot_cursor"].setEnabled(any(p.traces for p in pv.panes))
            self.actions["notes_cursor_pos"].setEnabled(bool(pv.cursors))
            has_traces = any(p.traces for p in pv.panes)
            for k in ("notes_pm", "notes_gm"):
                self.actions[k].setEnabled(pv.is_ac and has_traces)
            self.actions["notes_steps"].setEnabled(len(pv.steps()) > 1 and has_traces)
            self.actions["plot_clear_cursors"].setEnabled(bool(pv.cursors) or pv.mode is not None)
            self.actions["plot_undo"].setEnabled(pv.can_undo())
            self.actions["plot_redo"].setEnabled(pv.can_redo())
            self.actions["plot_reload"].setEnabled(pv.plt_path is not None)
            meas_on, legend_on = pv.side_shown()
            self.actions["plot_meas_panel"].setChecked(meas_on)
            self.actions["plot_step_legend"].setChecked(legend_on)
            self.actions["plot_step_legend"].setEnabled(len(pv.steps()) > 1)
            from .wavepanel import histogram_data
            self.actions["plot_histogram"].setEnabled(bool(histogram_data(pv)))
        if sw is not None:
            self.actions["view_opflags"].setChecked(sw.doc.scene.show_op_flags)
        self.actions["view_probe_ref"].setEnabled(sw is not None and sw.sim_plot is not None)
        self.actions["win_float"].setChecked(w is not None and w in self.floating)
        self._show_menus("waveform" if on_plot else "schematic" if w is not None else "empty")
        running = self.sim_thread is not None
        self.actions["sim_halt"].setEnabled(running)
        can_run = not running and (sw is not None or isinstance(w, TextWindow) or
                                   (on_plot and w.source is not None))
        self.actions["sim_run"].setEnabled(can_run)
        self.actions["sim_add_trace"].setEnabled(self.plot_window() is not None)
        self.actions["plot_autorange"].setEnabled(self.plot_window() is not None)
        self.actions["sim_clear"].setEnabled(sw is not None and bool(self.plot_windows(sw)))
        self.update_orient_actions()
        for a in self.actions.values():
            if hasattr(a, "alias_of"):
                a.setEnabled(self.actions[a.alias_of].isEnabled())
        self._sync_tabs()
        if self._hover_active and sw is not self._hover_owner:
            self._clear_hover()
        self.coord_label.setVisible(sw is not None)
        if sw is not None:
            sw._emit_coords()
        if hasattr(self, "welcome"):
            empty = not self.mdi.subWindowList()
            self.welcome.setVisible(empty)
            if empty:
                self.mdi._position_welcome()
        if w is not None:
            self.setWindowTitle(f"{APP_NAME} - [{w.title}]")
        else:
            self.setWindowTitle(APP_NAME)

    def update_orient_actions(self, *_):
        """Rotate/Mirror are only enabled while a part is being placed or carried (LTspice)."""
        sw = self.schematic()
        tool = sw.tool if sw else None
        on = tool is not None and (type(tool).__name__ == "PlaceTool" or getattr(tool, "carry", None) is not None)
        for k in ("edit_rotate", "edit_mirror"):
            self.actions[k].setEnabled(bool(on))

    def _plot_viewer(self):
        pw = self.plot_window()
        return pw.viewer if pw else None

    # ------------------------------------------------------------ windows
    def active_widget(self):
        aw = QApplication.activeWindow()
        if aw is not None and aw in getattr(self, "floating", []):
            return aw
        sub = self.mdi.activeSubWindow()
        return sub.widget() if sub else None

    def schematic(self) -> SchematicWindow | None:
        w = self.active_widget()
        return w if isinstance(w, SchematicWindow) else None

    @staticmethod
    def _sim_root(sw):
        if isinstance(sw, SchematicWindow) and sw.hier_root is not None and isValid(sw.hier_root):
            return sw.hier_root
        return sw

    def plot_window(self, for_schematic=None, slot=0) -> PlotWindow | None:
        w = self.active_widget()
        if for_schematic is None and isinstance(w, PlotWindow):
            return w
        target = self._sim_root(for_schematic or self.schematic())
        for sub in self.mdi.subWindowList():
            pw = sub.widget()
            if isinstance(pw, PlotWindow) and (target is None or pw.source is target) and pw.slot == slot:
                return pw
        return None

    def plot_windows(self, for_schematic):
        target = self._sim_root(for_schematic)
        return [s.widget() for s in self.mdi.subWindowList()
                if isinstance(s.widget(), PlotWindow) and s.widget().source is target]

    def _add_window(self, widget, title):
        sub = self.mdi.addSubWindow(widget)
        sub.setWindowTitle(title)
        sub.setWindowIcon(icons.icon(self._doc_icon(widget)))
        if hasattr(widget, "title_changed"):
            widget.title_changed.connect(
                lambda: isValid(sub) and isValid(widget) and (sub.setWindowTitle(widget.title), self._update_actions()))
        if hasattr(widget, "status"):
            widget.status.connect(self._set_status_text)
        widget.destroyed.connect(lambda *_: isValid(self.mdi) and self._update_actions())
        sub.show()
        if len(self.mdi.subWindowList()) == 1:
            sub.showMaximized()
        self.mdi.setActiveSubWindow(sub)
        return sub

    def _attach_schematic(self, doc):
        w = SchematicWindow(doc, self)
        w.mode_changed.connect(self.update_orient_actions)
        w.probed.connect(lambda expr, w=w: self._probe(w, expr))
        w.coords_changed.connect(self._update_coords)
        w.hover_changed.connect(lambda text, w=w: self._update_hover(w, text))
        self._add_window(w, w.title)
        self.autosaver.track(w)
        return w

    def _apply_status_style(self, hover: bool):
        if hover:
            from .appearance import is_dark
            color = "#b8c7d4" if is_dark() else "#4a5560"
            self.status_label.setFont(self._status_hover_font)
            self.status_label.setStyleSheet(f"color: {color};")
        else:
            self.status_label.setFont(self._status_normal_font)
            self.status_label.setStyleSheet("")

    def _set_status_text(self, text: str):
        self._status_base = text
        if self._hover_active:
            owner = self._hover_owner
            self._hover_active = False
            self._hover_owner = None
            if owner is not None and isValid(owner):
                owner._last_hover = ""
            self._apply_status_style(hover=False)
        self.status_label.setText(text)

    def _update_hover(self, owner, text: str):
        if owner is not self.schematic() or self.sim_thread is not None:
            if self._hover_active and owner is self._hover_owner:
                self._clear_hover()
            return
        if text:
            if not self._hover_active:
                self._status_base = self.status_label.text()
                self._hover_active = True
                self._apply_status_style(hover=True)
            self._hover_owner = owner
            self.status_label.setText(text)
        elif self._hover_active:
            self._clear_hover()

    def _clear_hover(self):
        if not self._hover_active:
            return
        owner = self._hover_owner
        self._hover_active = False
        self._hover_owner = None
        if owner is not None and isValid(owner):
            owner._last_hover = ""
        self._apply_status_style(hover=False)
        self.status_label.setText(self._status_base)

    def _update_coords(self, text: str):
        if self.schematic() is not None:
            self.coord_label.setText(text)
            self.coord_label.show()

    def import_model(self):
        sw = self.schematic()
        if sw is not None:
            from .model_import import ask_and_place
            ask_and_place(self, sw)

    def open_dropped(self, files, sw=None):
        """Files dropped on the window: schematics, waveforms and netlists open; SPICE model
        files (.lib, .sub, .mod...) are placed on the schematic they were dropped on."""
        from . import model_import
        target = sw or self.schematic()
        for f in files:
            if Path(f).suffix.lower() in (".asc", ".raw", ".net", ".plt"):
                self.open_file(f)
            elif target is not None and model_import.is_model_file(f):
                self.activate_window_of(target)
                model_import.place_from_file(self, target, f)
            elif Path(f).is_file():
                self.open_file(f)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        files = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if files:
            ev.acceptProposedAction()
            self.open_dropped(files)

    def recover_document(self, text, original=None):
        """Open an autosaved copy (ui/autosave.py) under its original path, marked modified;
        Undo goes back to the version on disk."""
        from .document import _Snapshot
        sch = asc.parse_asc(text)
        sch.path = Path(original) if original else None
        doc = SchematicDocument(sch)
        try:
            before = asc.load_asc(sch.path).to_text() if sch.path and sch.path.exists() else None
        except (OSError, ValueError):
            before = None
        before = before or asc.Schematic(items=[]).to_text()
        if before != text:
            doc.undo.push(_Snapshot(doc, before, text, "Recover Unsaved Work"))
        return self._attach_schematic(doc)

    # ------------------------------------------------------------ file
    def new_schematic(self):
        self.untitled += 1
        doc = SchematicDocument(asc.Schematic(items=[]))
        self._attach_schematic(doc)

    def symbol_window(self):
        from .symbol_window import SymbolWindow
        w = self.active_widget()
        return w if isinstance(w, SymbolWindow) else None

    def _attach_symbol(self, win):
        sub = self._add_window(win, win.title)
        win.status.connect(self._set_status_text)
        win.coords_changed.connect(self.coord_label.setText)
        win.title_changed.connect(lambda sub=sub, win=win: (
            (sub.setWindowTitle(win.title), self._sync_tabs()) if sub in self.mdi.subWindowList() else None))
        win.doc.undo.indexChanged.connect(self._update_actions)
        self._update_actions()
        return win

    def new_symbol(self):
        from .symbol_window import SymbolWindow
        return self._attach_symbol(SymbolWindow.new_blank(symbol_type="CELL"))

    def new_sheet_symbol(self):
        from .symbol_window import SymbolWindow
        sw = self.schematic()
        if sw is None:
            return self.new_symbol()
        name = sw.doc.path.stem if sw.doc.path else "Block1"
        win = SymbolWindow.from_schematic(sw.doc, name=name)
        return self._attach_symbol(win)

    def open_dialog(self):
        start = self.settings.value("file/last_dir", str(config.EXAMPLES_DIR))
        path, _ = QFileDialog.getOpenFileName(
            self, "Open", start,
            "LTspice files (*.asc *.asy *.net *.cir *.sp *.raw);;Schematics (*.asc);;Symbols (*.asy);;"
            "Netlists (*.net *.cir *.sp);;Waveforms (*.raw);;All files (*)")
        if path:
            self.open_file(path)

    def open_examples(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Example", str(config.EXAMPLES_DIR),
                                              "Schematics (*.asc)")
        if path:
            self.open_file(path)

    def descend_schematic(self, path, root, hier_path, port_nets=None):
        """Open (or activate) a hierarchical child sheet and attach it to `root`'s simulation."""
        path = Path(path)
        self.open_file(path)
        target = path.resolve()
        for w in self._all_widgets():
            if isinstance(w, SchematicWindow) and w.doc.path and w.doc.path.resolve() == target:
                w.set_hier_context(root, hier_path, port_nets)
                self._set_status_text(f"Hierarchy: {':'.join(hier_path)}")
                self._update_actions()
                return w
        return None

    def _sync_hier_children(self, root, plot):
        for w in self._all_widgets():
            if isinstance(w, SchematicWindow) and w.hier_root is root:
                w.sim_plot = plot
                w._op_vectors_for = None

    def _sync_hier_op(self, root, values):
        for w in self._all_widgets():
            if isinstance(w, SchematicWindow) and w.hier_root is root:
                w.sync_op_values(values)

    def open_file(self, path):
        from .symbol_window import SymbolWindow
        path = Path(path)
        for sub in self.mdi.subWindowList():
            w = sub.widget()
            if isinstance(w, (SchematicWindow, SymbolWindow)) and w.doc.path and w.doc.path.resolve() == path.resolve():
                self.mdi.setActiveSubWindow(sub)
                return
        self.settings.setValue("file/last_dir", str(path.parent))
        self._add_recent(path)
        ext = path.suffix.lower()
        try:
            if ext == ".asc":
                self._attach_schematic(SchematicDocument.open(path))
            elif ext == ".asy":
                self._attach_symbol(SymbolWindow.open_file(path))
            elif ext == ".raw":
                plots = read_raw(path)
                plot = next((p for p in plots if p.analysis != "op"), plots[0])
                self._show_plot(None, plot, path.name)
            else:
                text = path.read_bytes().decode("latin-1")
                self._add_window(TextWindow(path.name, text, path), path.name)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Open", f"Could not open {path}:\n{e}")

    def _recent(self):
        v = self.settings.value("file/recent", []) or []
        return [v] if isinstance(v, str) else list(v)      # one entry comes back as a str

    def _add_recent(self, path):
        rec = [p for p in self._recent() if p != str(path)]
        rec.insert(0, str(path))
        self.settings.setValue("file/recent", rec[:10])
        self._refresh_recent()

    def _refresh_recent(self):
        if hasattr(self, "welcome"):
            self.welcome.refresh_recent()
            if self.welcome.isVisible():
                self.mdi._position_welcome()
        if not hasattr(self, "recent_menu"):
            return
        for menu in self.recent_menus:
            menu.clear()
            for p in self._recent():
                menu.addAction(p, lambda p=p: self.open_file(p))

    def close_active(self):
        sub = self.mdi.activeSubWindow()
        if sub:
            sub.close()

    def save(self):
        symw = self.symbol_window()
        if symw is not None:
            return symw.save()
        sw = self.schematic()
        if sw is None:
            return False
        if sw.doc.path is None:
            return self.save_as()
        sw.doc.save()
        return True

    def save_as(self):
        symw = self.symbol_window()
        if symw is not None:
            ok = symw.save_as()
            if ok and symw.path:
                self._add_recent(symw.path)
            return ok
        sw = self.schematic()
        if sw is None:
            return False
        start = str(sw.doc.path or Path(self.settings.value("file/last_dir", str(Path.home()))) / "Draft1.asc")
        path, _ = QFileDialog.getSaveFileName(self, "Save As", start, "Schematics (*.asc)")
        if not path:
            return False
        if not path.lower().endswith(".asc"):
            path += ".asc"
        sw.doc.save(path)
        sw.title_changed.emit()
        self._add_recent(path)
        return True

    def save_all(self):
        from .symbol_window import SymbolWindow
        cur = self.mdi.activeSubWindow()
        for sub in self.mdi.subWindowList():
            w = sub.widget()
            if isinstance(w, (SchematicWindow, SymbolWindow)) and w.doc.modified:
                self.mdi.setActiveSubWindow(sub)
                self.save()
        if cur:
            self.mdi.setActiveSubWindow(cur)

    def closeEvent(self, ev):
        for sub in self.mdi.subWindowList():
            w = sub.widget()
            if isinstance(w, SchematicWindow) and w.doc.modified:
                self.mdi.setActiveSubWindow(sub)
                r = QMessageBox.question(self, APP_NAME, f"Save changes to {w.doc.title}?",
                                         QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                if r == QMessageBox.Cancel or (r == QMessageBox.Yes and not self.save()):
                    ev.ignore()
                    return
        self.settings.setValue("main/geometry", self.saveGeometry())
        self.autosaver.discard_open()
        if getattr(self, "mcp_host", None) is not None:
            self.mcp_host.stop()
        self.halt_simulation()
        ev.accept()

    def _render_active(self):
        """Render the active schematic to a QImage."""
        sw = self.schematic()
        if sw is None:
            return None
        sc = sw.doc.scene
        rect = sc.itemsBoundingRect().adjusted(-32, -32, 32, 32)
        scale = 2.0
        img = QImage(int(rect.width() * scale), int(rect.height() * scale), QImage.Format_ARGB32)
        img.fill(Qt.white)
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        sc.render(p, source=rect)
        p.end()
        return img

    def export_image(self):
        img = self._render_active()
        if img is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export as Image", "", "PNG (*.png);;SVG (*.svg)")
        if path:
            img.save(path)

    def copy_bitmap(self):
        w = self.active_widget()
        img = w.viewer.grab().toImage() if isinstance(w, PlotWindow) else self._render_active()
        if img is not None:
            QApplication.clipboard().setImage(img)

    # ------------------------------------------------------------ edit / view
    def _undo(self, undo):
        sw = self.schematic()
        if sw:
            sw.set_tool(None)
            stack = sw.doc.undo
            if not (stack.canUndo() if undo else stack.canRedo()):
                # LTspice says so in a small message box
                QMessageBox.information(self, APP_NAME, "Nothing to Undo" if undo else "Nothing to Redo")
                return
            (stack.undo if undo else stack.redo)()

    def ensure_library(self):
        """First-run setup when the LTspice library is missing; open schematics then redraw
        with the real symbols. True if the library is there."""
        from .setup_dialog import ensure_library, library_missing
        was_missing = library_missing()
        ok = ensure_library(self)
        if ok and was_missing:
            for sub in self.mdi.subWindowList():
                if isinstance(sub.widget(), SchematicWindow):
                    sub.widget().doc.scene.rebuild()
        return ok

    def pick_component(self):
        sw = self.schematic()
        if sw is None or not self.ensure_library():
            return
        dlg = ComponentDialog(sw.doc.lib, self)
        if dlg.exec() == QDialog.Accepted and dlg.selected:
            sw.place_symbol(dlg.selected)
        elif dlg.open_example:
            self.open_file(dlg.open_example)

    def zoom_fit(self):
        sw = self.schematic()
        if sw:
            sw.view.zoom_to_fit()
        pw = self.plot_window()
        if pw and self.active_widget() is pw:
            pw.viewer.autorange()

    def _zoom_area(self):
        sw = self.schematic()
        if sw:
            sw.start_zoom_area()
        elif isinstance(self.active_widget(), PlotWindow):
            self.status_label.setText("Drag a box in the plot to zoom in")

    def _zoom_back(self):
        sw = self.schematic()
        if sw:
            sw.view.zoom_back()
        elif isinstance(self.active_widget(), PlotWindow):
            for pane in self.active_widget().viewer.panes:
                pane.plot.getPlotItem().getViewBox().scaleBy(2.0)

    def find_text(self):
        """Edit > Search: highlight every object whose name, value or text contains the string."""
        sw = self.schematic()
        if sw is None:
            return
        text, ok = QInputDialog.getText(self, "Search", "Search for text string:")
        if not ok or not text:
            return
        n = sw.find_text(text)
        self.status_label.setText(f"{n} match(es) for \"{text}\"" if n else f"\"{text}\" not found")

    def _zoom(self, f):
        sw = self.schematic()
        if sw:
            sw.view.zoom(f)

    def toggle_grid(self, on):
        if isinstance(self.active_widget(), PlotWindow):
            # Ctrl+G in a waveform window toggles the plot grid (Plot Settings > Grid)
            self.actions["view_grid"].blockSignals(True)
            self.actions["view_grid"].setChecked(not on)
            self.actions["view_grid"].blockSignals(False)
            v = self.active_widget().viewer
            v.set_grid(not v.show_grid)
            self.actions["plot_grid"].setChecked(v.show_grid)
            return
        from .settings_dialog import put
        put("view/grid", on)
        for sub in self.mdi.subWindowList():
            w = sub.widget()
            if isinstance(w, SchematicWindow):
                w.view.show_grid = on
                w.view.viewport().update()

    def open_sheet_symbol(self):
        """Show the block symbol of this sheet, generating it from the I/O ports if needed."""
        sw = self.schematic()
        if sw is None:
            return
        if sw.doc.path is None:
            QMessageBox.information(self, "Hierarchy", "Save the schematic first.")
            return
        from ..model.asy import load_asy
        from ..model.symgen import sheet_ports, write_symbol_for
        asy = sw.doc.path.with_suffix(".asy")
        if not asy.exists():
            if not sheet_ports(sw.doc.sch):
                QMessageBox.information(self, "Hierarchy",
                                        "Add I/O port labels (F4, Input/Output) to this sheet first.")
                return
            if sw.doc.modified:
                sw.doc.save()
            write_symbol_for(sw.doc.path)
            sw.doc.lib._cache.clear()
        from .component_dialog import SymbolPreview
        dlg = QDialog(self)
        dlg.setWindowTitle(asy.name)
        lay = QVBoxLayout(dlg)
        prev = SymbolPreview()
        prev.set_symbol(load_asy(asy))
        lay.addWidget(prev)
        lay.addWidget(QLabel(f"{asy}\nPlace it in a parent schematic with F2 (same folder)."))
        dlg.exec()

    def toggle_unconnected(self, on):
        from .settings_dialog import put
        put("drafting/mark_unconnected", on)
        for sub in self.mdi.subWindowList():
            w = sub.widget()
            if isinstance(w, SchematicWindow):
                w.view.mark_unconnected = on
                w.view.viewport().update()

    def export_waveform_data(self):
        """File > Export: the plotted traces as tab-separated text (first .step run)."""
        pw = self.plot_window()
        if pw is None:
            QMessageBox.information(self, "Export", "Open a waveform window first.")
            return
        if not pw.viewer.trace_names():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export data as text", "", "Text (*.txt)")
        if path:
            pw.viewer.export_text(path)

    def export_plot(self):
        pw = self.plot_window()
        if pw is not None:
            from .plot_export import ExportDialog
            ExportDialog(pw.viewer, self).exec()

    def show_netlist(self):
        sw = self.schematic()
        if sw is None:
            return
        nl = generate_netlist(sw.doc.sch, sw.doc.lib)
        self._add_window(TextWindow(f"{sw.doc.title} netlist", self._netlist_style(nl.text)),
                         f"{Path(sw.doc.title).stem}.net")

    @staticmethod
    def _netlist_style(text):
        """Settings > Netlist Options: convert µ to u, reverse the component order."""
        from .settings_dialog import get
        if get("netlist/convert_mu"):
            text = text.replace("µ", "u").replace("μ", "u")
        if get("netlist/reverse_order"):
            lines = text.splitlines()
            idx = [i for i, l in enumerate(lines) if l[:1].isalpha()]
            for i, l in zip(idx, [lines[i] for i in reversed(idx)]):
                lines[i] = l
            text = "\n".join(lines) + "\n"
        return text

    def show_bom(self):
        sw = self.schematic()
        if sw is None:
            return
        rows = {}
        for s in sw.doc.sch.symbols:
            sym = sw.doc.lib.get(s.symbol, sw.doc.local_dirs)
            val = s.attrs.get("Value") or (sym.attrs.get("Value", "") if sym else "")
            rows.setdefault((s.symbol, val), []).append(s.name)
        lines = ["Bill of Materials", "", f"{'Qty':<5}{'Part':<24}{'Value':<20}Reference"]
        for (symn, val), names in sorted(rows.items()):
            lines.append(f"{len(names):<5}{symn:<24}{val:<20}{', '.join(sorted(names))}")
        self._add_window(TextWindow("Bill of Materials", "\n".join(lines)), "Bill of Materials")

    def show_log(self):
        text = getattr(self, "last_log", "") or "No simulation has been run."
        self._add_window(TextWindow("SPICE Error Log", text), "SPICE Error Log")

    def open_settings(self, tab=None):
        from .settings_dialog import SettingsDialog
        if SettingsDialog(self, tab if isinstance(tab, str) else None).exec() == QDialog.Accepted:
            self.apply_settings()

    def color_prefs(self):
        from .color_dialog import ColorDialog
        if ColorDialog(self).exec() == QDialog.Accepted:
            for sub in self.mdi.subWindowList():
                w = sub.widget()
                if isinstance(w, SchematicWindow):
                    w.doc.scene.rebuild()
                    w.view.viewport().update()

    # ------------------------------------------------------------ window menu
    def tile_horizontal(self):
        subs = [s for s in self.mdi.subWindowList() if s.isVisible()]
        if not subs:
            return
        h = self.mdi.viewport().height() // len(subs)
        w = self.mdi.viewport().width()
        for i, s in enumerate(subs):
            s.showNormal()
            s.setGeometry(0, i * h, w, h)

    def tile_vertical(self):
        subs = [s for s in self.mdi.subWindowList() if s.isVisible()]
        if not subs:
            return
        w = self.mdi.viewport().width() // len(subs)
        h = self.mdi.viewport().height()
        for i, s in enumerate(subs):
            s.showNormal()
            s.setGeometry(i * w, 0, w, h)

    def toggle_tabs(self, on):
        self.settings.setValue("view/window_tabs", on)
        if hasattr(self, "tabs"):
            self.tabs.setVisible(on)

    def _sync_tabs(self):
        subs = [s for s in self.mdi.subWindowList() if isValid(s)]
        self._syncing_tabs = True
        try:
            if subs != self._tab_subs:
                while self.tabs.count():
                    self.tabs.removeTab(0)
                for sub in subs:
                    self.tabs.addTab(sub.windowIcon(), "")
                self._tab_subs = subs
            for i, sub in enumerate(subs):
                w = sub.widget()
                self.tabs.setTabText(i, getattr(w, "title", sub.windowTitle()) if w else sub.windowTitle())
            active = self.mdi.activeSubWindow()
            if active in subs:
                self.tabs.setCurrentIndex(subs.index(active))
        finally:
            self._syncing_tabs = False

    def _tab_clicked(self, i):
        if self._syncing_tabs or not 0 <= i < len(self._tab_subs):
            return
        sub = self._tab_subs[i]
        if isValid(sub):
            if sub.isMinimized():
                sub.showNormal()
            self.mdi.setActiveSubWindow(sub)

    # ------------------------------------------------------------ simulation
    def edit_sim_command(self):
        sw = self.schematic()
        if sw is None:
            return
        existing = next((t for t in sw.doc.sch.texts if t.is_directive and
                         t.body.split()[0].lower() in ANALYSES if t.body.split()), None)
        dlg = dialogs.SimCommandDialog(self, existing.body.splitlines()[0] if existing else "")
        if dlg.exec() != QDialog.Accepted:
            return False
        cmd = dlg.command()
        if existing:
            sw.doc.begin()
            lines = existing.body.splitlines()
            lines[0] = cmd
            existing.text = "!" + "\\n".join(lines)
            sw.doc.commit("Edit Simulation Command")
        else:
            sw.set_tool(sw_tools_place_text(sw, cmd))
        return True

    def run_simulation(self, _checked=False, target=None, interactive=True):
        """Run the active (or given) schematic or netlist. interactive=False (an AI assistant via
        MCP) never opens dialogs; returns (started, message)."""
        if self.sim_thread is not None:
            return False, "a simulation is already running"
        w = target if target is not None else self.active_widget()
        if isinstance(w, PlotWindow) and w.source is not None:
            w = w.source
        from .settings_dialog import get, paths, spice_options
        if get("operation/save_on_run"):
            self.save_all()
        if isinstance(w, SchematicWindow):
            if not any(t.is_directive and t.body.split() and t.body.split()[0].lower() in ANALYSES
                       for t in w.doc.sch.texts) and not any(
                    l.strip().lower().startswith(ANALYSES) for t in w.doc.sch.texts if t.is_directive
                    for l in t.body.splitlines()):
                if not interactive:
                    return False, "the schematic has no analysis command (.tran, .ac, .dc, .op, .noise, .tf)"
                self.edit_sim_command()
                return False, "no analysis command"
            if interactive and get("tux/check_before_run"):
                issues = self.check_circuit(sw=w, before_run=True)
                errors = [i for i in issues if i.severity == "error"]
                if errors:
                    text = "\n".join(f"• {i.message}" for i in errors[:6]) + \
                        (f"\n... and {len(errors) - 6} more" if len(errors) > 6 else "")
                    r = QMessageBox.warning(
                        self, APP_NAME, f"The circuit check found {len(errors)} problem(s) that will "
                        f"probably spoil the simulation:\n\n{text}\n\nDetails are in the Problems "
                        f"panel. Simulate anyway?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                    if r != QMessageBox.Yes:
                        return False, "stopped by the circuit check"
            nl = generate_netlist(w.doc.sch, w.doc.lib)
            if nl.errors and interactive:
                QMessageBox.warning(self, "Netlist", "\n".join(nl.errors))
            base = (w.doc.path.with_suffix("") if w.doc.path
                    else config.DATA_DIR / "untitled" / f"Draft{self.untitled or 1}")
            if w.doc.path:
                nl_path = w.doc.path.with_suffix(".net")
                try:
                    nl_path.write_text(self._netlist_style(nl.text), encoding="latin-1", errors="replace")
                except OSError:
                    base = config.DATA_DIR / "runs" / w.doc.path.stem
            text = nl.text
            sim_dirs = list(w.doc.local_dirs)
        elif isinstance(w, TextWindow):
            base = (w.path.with_suffix("") if w.path else config.DATA_DIR / "runs" / "netlist")
            text = w.toPlainText()
            sim_dirs = [w.path.parent] if w.path else []
        else:
            return False, "nothing to simulate: activate a schematic or netlist"
        # Settings > Waveforms: keep .raw/.log files in one directory
        if get("waveform/raw_dir_on") and get("waveform/raw_dir"):
            base = Path(get("waveform/raw_dir")).expanduser() / base.name
        # Settings > SPICE: non-default tolerances and integration method
        opts = spice_options()
        if opts:
            from ..sim.runner import _with_options
            text = _with_options(text, opts)
        from .settings_dialog import run_options
        user = get("paths/user_dir")
        sim = Simulator(text, base, sim_dirs + [Path(p) for p in paths("paths/lib_paths")] +
                        ([Path(user).expanduser()] if user else []), run_options())
        self.sim_owner = w
        self._sim_netlist = text
        self._sim_interactive = interactive
        self.sim_banner.hide()
        self.sim_thread = SimThread(sim)
        self.sim_thread.done.connect(self._sim_done)
        import time
        self._sim_started = time.monotonic()
        self._clear_hover()
        self._tick_sim_status()
        self.sim_progress.show()
        self.sim_halt_btn.show()
        self._sim_timer.start()
        self.sim_thread.start()
        self._update_actions()
        return True, "\n".join(nl.errors) if isinstance(w, SchematicWindow) else ""

    def _tick_sim_status(self):
        import time
        elapsed = max(0.0, time.monotonic() - getattr(self, "_sim_started", time.monotonic()))
        name = (self.sim_owner.title.rstrip("*")
                if self.sim_owner is not None and isValid(self.sim_owner) else "circuit")
        self.status_label.setText(f"Simulating {name}... {elapsed:.1f}s")

    def activate_window_of(self, widget):
        for sub in self.mdi.subWindowList():
            if sub.widget() is widget:
                self.mdi.setActiveSubWindow(sub)
                return

    def check_circuit(self, _checked=False, sw=None, before_run=False):
        """Simulate > Check Circuit (TuxSpice): list problems in the Problems panel. Returns
        the issues found."""
        from ..model.check import check_schematic
        sw = sw or self.schematic()
        if sw is None:
            return []
        try:
            issues = check_schematic(sw.doc.sch, sw.doc.lib)
        except Exception as e:  # noqa: BLE001 - a checker bug must never block a run
            self.status_label.setText(f"Circuit check failed: {e}")
            return []
        if issues or not before_run:
            self.problems.show_issues(sw, issues, f"Check of {sw.title.rstrip('*')}")
            self.problems.kind = "check"
        else:
            self.problems.clear_for(sw)
        return issues

    def halt_simulation(self):
        if self.sim_thread is not None:
            self.sim_thread.sim.cancel()
            self.sim_thread.wait(3000)

    def _sim_done(self, res: SimResult):
        import time
        owner = self.sim_owner
        self.sim_thread = None
        self._sim_timer.stop()
        self.sim_progress.hide()
        self.sim_halt_btn.hide()
        elapsed = max(0.0, time.monotonic() - getattr(self, "_sim_started", time.monotonic()))
        self.last_log = "\n".join(res.errors + res.warnings) + ("\n\n" if res.errors or res.warnings else "") + res.log
        if res.measurements:
            self.last_log = "Measurements:\n" + "\n".join(f"{k}: {v}" for k, v in res.measurements) \
                + "\n\n" + self.last_log
        if owner is not None and isValid(owner):
            owner.sim_log = self.last_log           # per document, for MCP get_spice_log
            owner.sim_plots = res.plots if res.ok else None
        self._update_actions()
        self._notify_done(owner, res)
        if not res.ok:
            self.status_label.setText(f"Simulation failed ({elapsed:.2f}s)")
            from ..sim.diagnose import explain
            issues = explain(res.log, res.errors, getattr(self, "_sim_netlist", ""))
            src = owner if isinstance(owner, SchematicWindow) and isValid(owner) else None
            name = owner.title.rstrip("*") if owner is not None and isValid(owner) else "simulation"
            self.problems.show_issues(src, issues, f"Run of {name} failed")
            self.problems.kind = "run"
            joined = "\n".join(res.errors + res.warnings)
            if "encrypted" in joined.lower() and "behavioural clone" not in joined.lower():
                banner_msg = "Encrypted ADI model detected (no TuxSpice behavioural clone available yet)."
            elif issues:
                banner_msg = issues[0].message
            elif res.errors:
                banner_msg = res.errors[0]
            else:
                banner_msg = "Simulation failed — see SPICE Error Log for details."
            self.sim_banner.show_message("error", "Simulation failed", banner_msg, show_problems=bool(issues))
            if not getattr(self, "_sim_interactive", True):
                self.status_label.setText("Simulation failed (started by an AI assistant; see Ctrl+L)")
                return
            text = "\n\n".join(i.message + (f"\n{i.hint}" if i.hint else "") for i in issues[:4])
            text = text or "\n".join(res.errors[:12]) or "Simulation failed"
            if issues and res.errors:
                text += "\n\nngspice said:\n" + "\n".join(res.errors[:6])
            msg = QMessageBox(QMessageBox.Critical, APP_NAME, text, parent=self)
            msg.setDetailedText(res.log[-20000:])
            msg.exec()
            return
        clones = [w.split(":", 1)[0].strip() for w in res.warnings if "behavioural clone" in w.lower()]
        other_warns = [w for w in res.warnings if "behavioural clone" not in w.lower()]
        if clones:
            parts_str = ", ".join(dict.fromkeys(clones))
            extra = f" (+ {len(other_warns)} warning(s))" if other_warns else ""
            self.sim_banner.show_message(
                "info", "Behavioural clone",
                f"Using TuxSpice behavioural clone for {parts_str} (original ADI model is encrypted){extra}.",
            )
        elif other_warns:
            summary = other_warns[0] if len(other_warns) == 1 else f"{len(other_warns)} warnings — {other_warns[0]}"
            self.sim_banner.show_message("warning", "Warnings", summary)
        else:
            self.sim_banner.hide()
        self.status_label.setText(f"Simulation done in {elapsed:.2f}s"
                                  + (f" — {len(res.warnings)} warning(s), see Ctrl+L" if res.warnings else ""))
        if getattr(self.problems, "kind", None) == "run":
            self.problems.clear_for(owner)
        self._last_raw = res.raw_path
        plot = res.main_plot()
        if plot is None:
            return
        if plot.analysis == "op":
            self._show_op(plot, owner)
            return
        if plot.analysis == "pz":
            self._show_pz(plot, owner)
            return
        # LTspice names the waveform window after the .raw file
        title = f"{Path(owner.title.rstrip('*')).stem}.raw" if owner else plot.plotname
        if plot.analysis == "disto":
            # one window per harmonic; probes go to all of them
            sets = [p for p in res.plots if p.analysis == "disto"]
            for slot, p in enumerate(sets):
                self._show_plot(owner, p, f"{title} - {p.plotname.split('-')[-1].strip()}", slot)
            return
        self._show_plot(owner, plot, title)
        for pw in self.plot_windows(owner) if owner is not None else []:
            pw.viewer.set_meas_table(res.meas_table)

    def _notify_done(self, owner, res):
        """Desktop notification for a long run that ends while TuxSpice is in the background."""
        import time
        from . import notify
        elapsed = time.monotonic() - getattr(self, "_sim_started", time.monotonic())
        if not getattr(self, "_sim_interactive", True) or not notify.should_notify(elapsed):
            return
        name = owner.title.rstrip("*") if owner is not None and isValid(owner) else "Simulation"
        if res.ok:
            notify.notify(self, f"{name}: simulation done", f"Finished in {notify.duration(elapsed)}.")
        else:
            from ..sim.diagnose import explain
            issues = explain(res.log, res.errors)
            why = issues[0].message if issues else (res.errors[0] if res.errors else "")
            notify.notify(self, f"{name}: simulation failed",
                          f"After {notify.duration(elapsed)}. {why}".strip(), ok=False)

    def _show_op(self, plot, owner=None):
        if isinstance(owner, SchematicWindow):
            values = {}
            for v in plot.variables:
                n = lt_name(v.name)
                if n:
                    values[n.lower()] = float(plot.data[v.index][0].real)
            owner.doc.scene.op_values = values
            owner.doc.scene.rebuild()
            self._sync_hier_op(owner, values)
        dlg = QDialog(self)
        dlg.setWindowTitle("* Operating Point *")
        lay = QVBoxLayout(dlg)
        rows = [(lt_name(v.name), v) for v in plot.variables]
        rows = [(n, v) for n, v in rows if n]
        t = QTableWidget(len(rows), 3)
        t.setHorizontalHeaderLabels(["Name", "Value", "Type"])
        t.verticalHeader().hide()
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for r, (n, v) in enumerate(rows):
            t.setItem(r, 0, QTableWidgetItem(n))
            t.setItem(r, 1, QTableWidgetItem(f"{plot.data[v.index][0].real:.6g}"))
            t.setItem(r, 2, QTableWidgetItem("voltage" if n.startswith("V(") else "device_current"))
        lay.addWidget(t)
        dlg.resize(460, 520)
        dlg.show()

    def _show_pz(self, plot, owner=None):
        """.pz results (ngspice only): poles and zeros as a table, like the .op window."""
        import math
        rows = []
        for v in plot.variables:
            m = re.match(r"(?i)v\((pole|zero)\((\d+)\)\)$", v.name)
            if m:
                rows.append((m.group(1).title(), int(m.group(2)), complex(plot.data[v.index][0])))
        rows.sort(key=lambda r: (r[0] != "Pole", r[1]))
        stem = Path(owner.title.rstrip("*")).stem if owner else "netlist"
        dlg = QDialog(self)
        dlg.setWindowTitle(f"* Pole-Zero Analysis * {stem}")
        lay = QVBoxLayout(dlg)
        t = QTableWidget(len(rows), 6)
        t.setHorizontalHeaderLabels(["", "Real [rad/s]", "Imag [rad/s]", "Frequency", "Q", "Stable"])
        t.verticalHeader().hide()
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for r, (kind, n, s) in enumerate(rows):
            w0 = abs(s)
            q = (w0 / (-2 * s.real)) if s.real else math.inf
            vals = [f"{kind} {n}", f"{s.real:.6g}", f"{s.imag:.6g}", fmt(w0 / (2 * math.pi), "Hz", 5),
                    "∞" if math.isinf(q) else f"{q:.4g}",
                    ("yes" if s.real < 0 else "no") if kind == "Pole" else ""]
            for c, val in enumerate(vals):
                t.setItem(r, c, QTableWidgetItem(val))
        lay.addWidget(t)
        if not rows:
            lay.addWidget(QLabel("ngspice found no poles or zeros."))
        lay.addWidget(QLabel("Pole-zero analysis is an ngspice extension; LTspice has no .pz."))
        dlg.resize(640, 120 + 30 * max(len(rows), 2))
        dlg.show()
        self.pz_dialog = dlg

    def _new_viewer(self, plot, title):
        viewer = WaveformViewer(plot, title)
        viewer.status.connect(self._set_status_text)
        viewer.menu_provider = lambda pos, v=viewer: self._plot_context_menu(v, pos)
        viewer.traces_changed.connect(self._update_actions)
        return viewer

    def _plot_context_menu(self, viewer, pos):
        for sub in self.mdi.subWindowList():
            if isinstance(sub.widget(), PlotWindow) and sub.widget().viewer is viewer:
                self.mdi.setActiveSubWindow(sub)
        self.context_menu("waveform", pos)

    def _show_plot(self, owner, plot, title, slot=0):
        viewer = self._new_viewer(plot, title)
        pw = self.plot_window(owner, slot) if owner is not None else None
        if pw is not None:
            old = pw.viewer.trace_names()
            viewer.plt_path = pw.viewer.plt_path
            pw.replace_viewer(viewer)
            for expr in old:
                viewer.add_trace(expr)
        else:
            pw = PlotWindow(viewer, owner, slot)
            sub = self._add_window(pw, title)
            if owner is not None:
                self._tile_with(owner, sub)
                # the schematic stays active so it can be probed right away
                osub = next((s for s in self.mdi.subWindowList() if s.widget() is owner), None)
                if osub is not None:
                    self.mdi.setActiveSubWindow(osub)
            # LTspice restores the traces saved next to the schematic in <name>.plt
            plt = pltfile.plt_for(owner.doc.path) if isinstance(owner, SchematicWindow) else None
            if plt is not None:
                try:
                    layout = pltfile.read_plt(plt).get(plot.plotname.lower())
                except (OSError, ValueError):
                    layout = None
                if layout:
                    viewer.apply_layout(layout)
                    viewer.plt_path = plt
                    viewer.load_notes(pltfile.read_notes(plt))
        viewer.save_plot_settings.connect(lambda pw=pw: self.save_plot_settings(pw))
        if isinstance(owner, SchematicWindow):
            owner.sim_plot = plot
            self._sync_hier_children(owner, plot)
        pw.raw_path = getattr(self, "_last_raw", None)
        self._update_actions()

    def _tile_with(self, owner, plot_sub):
        """LTspice tiles every window horizontally after a run, the new plot on top and its
        schematic right below, and zooms each schematic to fit its tile."""
        osub = next((s for s in self.mdi.subWindowList() if s.widget() is owner), None)
        if osub is None or self.mdi.viewMode() == QMdiArea.TabbedView:
            return
        plots = sorted((s for s in self.mdi.subWindowList()
                        if isinstance(s.widget(), PlotWindow) and s.widget().source is owner),
                       key=lambda s: s.widget().slot)
        if plot_sub not in plots:
            plots.append(plot_sub)
        others = [s for s in self.mdi.subWindowList() if s.isVisible() and s not in plots and s is not osub]
        subs = plots + [osub] + others
        w = self.mdi.viewport().width()
        h = self.mdi.viewport().height()
        n = len(subs)
        for i, s in enumerate(subs):
            s.showNormal()
            s.setGeometry(0, i * h // n, w, (i + 1) * h // n - i * h // n)
        QApplication.processEvents()
        for s in subs:
            if isinstance(s.widget(), SchematicWindow):
                s.widget().view.zoom_to_fit()

    def _probe(self, sw, expr):
        for pw in self.plot_windows(sw):
            if pw.viewer.has_trace(expr):
                continue
            err = pw.viewer.add_trace(expr)
            if err:
                self.status_label.setText(err)

    def save_plot_settings(self, pw=None, ask=False):
        """Save Plot Settings (Ctrl+S in a plot) writes <schematic>.plt, which is reloaded after
        the next run; Save Plot Settings As asks for a name."""
        pw = pw or self.plot_window()
        if pw is None:
            return
        path = pw.viewer.plt_path
        if path is None:
            src = pw.source.doc.path if isinstance(pw.source, SchematicWindow) else None
            path = src.with_suffix(".plt") if src else None
        if ask or path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save Plot Settings As", str(path or ""),
                                                  "Plot settings (*.plt)")
            if not path:
                return
        name = pw.viewer.plot.plotname or "Transient Analysis"
        pltfile.write_plt(path, {name: pw.viewer.layout()})
        pltfile.write_notes(path, pw.viewer.notes_data())
        pw.viewer.plt_path = Path(path)
        self._update_actions()

    def show_fft(self):
        pw = self.plot_window()
        if pw is None or pw.viewer.is_ac:
            QMessageBox.information(self, "FFT", "Select a transient waveform window first.")
            return
        names = pw.viewer.trace_names()
        if not names:
            QMessageBox.information(self, "FFT", "Add a trace to the plot first.")
            return
        dlg = dialogs.FFTDialog(names, self)
        if dlg.exec() != QDialog.Accepted:
            return
        from ..sim.fft import fft_plot
        v = pw.viewer
        a, b = v.steps()[0]
        t = v.x[a:b]
        traces = {n: np.real(np.broadcast_to(np.asarray(v.vectors.eval(n)), v.x.shape))[a:b]
                  for n in dlg.selected()}
        t0, t1 = v.visible_x_range() if dlg.visible_only.isChecked() else (t[0], t[-1])
        plot = fft_plot(t, traces, npts=dlg.points(), window=dlg.window.currentText(), t0=t0, t1=t1)
        viewer = self._new_viewer(plot, f"FFT of {pw.title}")
        for n in traces:
            viewer.add_trace(n)
        self._add_window(PlotWindow(viewer, None), f"FFT of {pw.title}")

    def _side_panel(self, meas=None, legend=None):
        pv = self._plot_viewer()
        if pv is None:
            return
        from .settings_dialog import put
        if meas is not None:
            put("tux/meas_panel", meas)
        if legend is not None:
            put("tux/step_legend", legend)
        pv.set_side_panel(meas, legend)
        self._update_actions()

    def meas_histogram(self):
        pv = self._plot_viewer()
        if pv is not None:
            from .wavepanel import HistogramDialog
            HistogramDialog(pv, self).show()

    def add_traces(self):
        pw = self.plot_window()
        if pw:
            pw.viewer.add_traces_dialog()

    # ------------------------------------------------------------ help
    def show_shortcuts(self):
        """Help > Keyboard Shortcut Cheat Sheet: a small window that stays on top while you work
        (as LTspice's does), schematic and waveform keys side by side."""
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
        old = getattr(self, "_cheat_sheet", None)
        if old is not None and isValid(old):
            old.raise_()
            old.activateWindow()
            return
        groups = {"Schematic": [], "Waveform": [], "General": []}
        seen = set()
        for k, a in self.actions.items():
            if not a.shortcuts() or getattr(a, "on", "any") == "never":
                continue
            name = a.text().split(chr(9))[0].replace("&", "")
            group = {"sch": "Schematic", "paste": "Schematic", "plot": "Waveform"}.get(getattr(a, "on", ""), "General")
            keys = ", ".join(s.toString(QKeySequence.NativeText) for s in a.shortcuts())
            if (group, name) not in seen:
                seen.add((group, name))
                groups[group].append((name, keys))
        dlg = QDialog(self, Qt.Tool | Qt.WindowStaysOnTopHint)
        dlg.setWindowTitle("Keyboard Shortcuts")
        lay = QHBoxLayout(dlg)
        for title, rows in groups.items():
            t = QTableWidget(len(rows), 2)
            t.setHorizontalHeaderLabels([title, "Key"])
            t.verticalHeader().hide()
            t.setEditTriggers(QTableWidget.NoEditTriggers)
            t.setShowGrid(False)
            for r, (name, keys) in enumerate(sorted(rows, key=lambda x: x[0].lower())):
                t.setItem(r, 0, QTableWidgetItem(name))
                t.setItem(r, 1, QTableWidgetItem(keys))
            t.resizeColumnsToContents()
            t.horizontalHeader().setStretchLastSection(True)
            lay.addWidget(t)
        dlg.resize(980, 520)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self._cheat_sheet = dlg
        dlg.show()

    def edit_shortcuts(self):
        shortcuts.ShortcutDialog(self.actions, self).exec()

    def _show_help_text(self, name):
        p = config.HELP_DIR / name
        if not p.exists():
            QMessageBox.information(self, "Help", f"{name} not found. Re-run scripts/extract_msi.py.")
            return
        from ..model.textio import read_text
        w = TextWindow(name, read_text(p)[0])
        w.setReadOnly(True)
        self._add_window(w, name)

    def open_help(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        idx = config.HELP_DIR / "ltspice.htm"
        if idx.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(idx)))
        else:
            QMessageBox.information(self, "Help", "Help files not found. Run scripts/extract_msi.py.")

    def about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<b>{APP_NAME}</b><br>LTspice-compatible schematic capture and waveform "
                          "viewer for Linux.<br>Simulation engine: ngspice.<br><br>"
                          "Symbol and model libraries are read from your own LTspice installer.")

    # ------------------------------------------------------------ LTspice 26 menu commands
    def _set_print_mono(self, on):
        self.settings.setValue("print/monochrome", on)

    def _printer(self):
        from PySide6.QtPrintSupport import QPrinter
        if getattr(self, "printer", None) is None:
            self.printer = QPrinter(QPrinter.HighResolution)
        return self.printer

    def _paint_active(self, painter, page_rect=None):
        """Draw the active schematic or plot onto a printer/preview page."""
        w = self.active_widget()
        if isinstance(w, SchematicWindow):
            sc = w.doc.scene
            target = page_rect if page_rect is not None else painter.viewport()
            sc.render(painter, target, sc.itemsBoundingRect().adjusted(-32, -32, 32, 32))
        elif isinstance(w, PlotWindow):
            pm = w.viewer.grab()
            target = page_rect if page_rect is not None else painter.viewport()
            size = pm.size().scaled(target.size(), Qt.KeepAspectRatio)
            painter.drawPixmap(target.x(), target.y(), size.width(), size.height(), pm)

    def _print_to(self, printer):
        from PySide6.QtPrintSupport import QPrinter
        printer.setColorMode(QPrinter.GrayScale if self.actions["file_print_mono"].isChecked()
                             else QPrinter.Color)
        p = QPainter(printer)
        self._paint_active(p, printer.pageRect(QPrinter.DevicePixel).toRect().translated(
            -printer.pageRect(QPrinter.DevicePixel).toRect().topLeft()))
        p.end()

    def print_active(self):
        from PySide6.QtPrintSupport import QPrintDialog
        if self.active_widget() is None:
            return
        printer = self._printer()
        if QPrintDialog(printer, self).exec() == QDialog.Accepted:
            self._print_to(printer)

    def print_preview(self):
        from PySide6.QtPrintSupport import QPrintPreviewDialog
        if self.active_widget() is None:
            return
        dlg = QPrintPreviewDialog(self._printer(), self)
        dlg.paintRequested.connect(self._print_to)
        dlg.exec()

    def print_setup(self):
        from PySide6.QtPrintSupport import QPageSetupDialog
        QPageSetupDialog(self._printer(), self).exec()

    def write_image(self):
        """Tools > Write image to file: SVG (LTspice writes .emf, which Linux tools don't use)."""
        from PySide6.QtCore import QPoint, QRectF
        from PySide6.QtSvg import QSvgGenerator
        w = self.active_widget()
        if w is None:
            return
        stem = Path(getattr(w, "title", "image").rstrip("*")).stem
        path, _ = QFileDialog.getSaveFileName(self, "Write image to .svg file", f"{stem}.svg",
                                              "SVG image (*.svg);;PNG image (*.png)")
        if not path:
            return
        if path.lower().endswith(".png"):
            img = self._render_active() if isinstance(w, SchematicWindow) else w.viewer.grab().toImage()
            img.save(path)
            return
        gen = QSvgGenerator()
        gen.setFileName(path)
        if isinstance(w, SchematicWindow):
            r = w.doc.scene.itemsBoundingRect().adjusted(-32, -32, 32, 32)
        else:
            r = QRectF(w.viewer.rect())
        gen.setSize(r.size().toSize())
        gen.setViewBox(QRectF(0, 0, r.width(), r.height()))
        p = QPainter(gen)
        if isinstance(w, SchematicWindow):
            w.doc.scene.render(p, QRectF(0, 0, r.width(), r.height()), r)
        else:
            w.viewer.render(p, QPoint())
        p.end()

    def _set_line_style(self, style):
        self.line_style = style

    def recenter(self):
        """View > Recenter: center the drawing (or the plot data) without changing the zoom."""
        sw = self.schematic()
        if sw is not None:
            sw.view.centerOn(sw.doc.scene.itemsBoundingRect().center())
            return
        pw = self._plot_viewer()
        if pw is not None:
            pw.recenter()

    def toggle_anchors(self, on):
        from .settings_dialog import put
        put("view/mark_anchors", on)
        for sub in self.mdi.subWindowList():
            w = sub.widget()
            if isinstance(w, SchematicWindow):
                w.view.mark_anchors = on
                w.view.viewport().update()

    def toggle_op_flags(self, on):
        sw = self.schematic()
        if sw is not None:
            sw.doc.scene.show_op_flags = on
            sw.doc.scene.rebuild()

    def _bom_text(self, sw):
        rows = {}
        for s in sw.doc.sch.symbols:
            sym = sw.doc.lib.get(s.symbol, sw.doc.local_dirs)
            val = s.attrs.get("Value") or (sym.attrs.get("Value", "") if sym else "")
            rows.setdefault((s.symbol.replace("\\\\", "\\").split("\\")[-1], val), []).append(s.name)
        lines = ["--- Bill of Materials ---", f"{'Ref.':<16}{'Qty':<5}{'Part':<20}Value"]
        for (symn, val), names in sorted(rows.items(), key=lambda kv: sorted(kv[1])[0]):
            lines.append(f"{', '.join(sorted(names)):<16}{len(names):<5}{symn:<20}{val}")
        return "\n".join(lines)

    def bom_on_schematic(self):
        """View > Bill of Materials > Show on Schematic: place the BOM as a comment."""
        sw = self.schematic()
        if sw is None:
            return
        from ..model import asc as _asc
        from .tools import PlaceTool
        text = self._bom_text(sw).replace("\n", "\\n")
        sw.set_tool(PlaceTool(sw, lambda: [_asc.Text(0, 0, "Left", 2, ";" + text)], repeat=False,
                              label="Bill of Materials"))

    def bom_to_clipboard(self):
        sw = self.schematic()
        if sw is not None:
            QApplication.clipboard().setText(self._bom_text(sw))
            self.status_label.setText("Bill of Materials copied to the clipboard")

    def set_probe_reference(self):
        sw = self.schematic()
        if sw is not None:
            sw.pick_probe_reference()

    def clear_waveforms(self):
        sw = self.schematic()
        for pw in self.plot_windows(sw) if sw else []:
            pw.viewer.clear()

    def generate_subckt(self):
        """Hierarchy > Generate Subckt Netlist: this sheet as a .subckt, its I/O ports as pins."""
        sw = self.schematic()
        if sw is None:
            return
        from ..model.netlist import subckt_netlist
        name = Path(sw.doc.title.rstrip("*")).stem or "sheet"
        text, errors = subckt_netlist(sw.doc.sch, sw.doc.lib, name)
        QApplication.clipboard().setText(text)
        self._add_window(TextWindow(f"{name}.sub", text), f"{name}.sub")
        self.status_label.setText("Subcircuit netlist copied to the clipboard"
                                  + (f" ({len(errors)} problem(s))" if errors else ""))

    def export_pcb_netlist(self):
        """Tools > Export Netlist: an ASCII netlist for PCB layout tools."""
        sw = self.schematic()
        if sw is None:
            return
        from ..model.pcbnetlist import FORMATS, export
        fmt_name, ok = QInputDialog.getItem(self, "Export Netlist", "Netlist format:", list(FORMATS), 0, False)
        if not ok:
            return
        ext = FORMATS[fmt_name]
        stem = (sw.doc.path.with_suffix(ext) if sw.doc.path else Path(f"Draft1{ext}"))
        path, _ = QFileDialog.getSaveFileName(self, "Export Netlist", str(stem), f"Netlist (*{ext});;All files (*)")
        if path:
            Path(path).write_text(export(sw.doc.sch, sw.doc.lib, fmt_name), encoding="latin-1", errors="replace")
            self.status_label.setText(f"Wrote {fmt_name} netlist {Path(path).name}")

    def execute_meas_script(self):
        """File > Execute .MEAS Script: evaluate .meas statements from a file on this plot."""
        pw = self.plot_window()
        if pw is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Execute .MEAS Script", self.settings.value("file/last_dir", ""),
                                              "Measurement scripts (*.meas *.txt *.cir *.net);;All files (*)")
        if not path:
            return
        from ..model.textio import read_text
        from ..sim import measure
        lines = [l for l in read_text(Path(path))[0].splitlines() if l.strip().lower().startswith(".meas")]
        parsed = [m for m in (measure.parse(l) for l in lines) if m]
        if not parsed:
            QMessageBox.information(self, "Execute .MEAS Script", "No .meas statements found.")
            return
        rows = measure.run_measures(parsed, [pw.viewer.plot])
        text = "\n".join(f"{k}: {v}" for k, v in rows)
        self.last_log = (getattr(self, "last_log", "") or "") + f"\n\n{Path(path).name}:\n" + text
        w = TextWindow(f"{Path(path).name} results", text)
        w.setReadOnly(True)
        self._add_window(w, w.title)

    def open_plot_settings(self):
        pw = self.plot_window()
        if pw is None:
            return
        start = str(pw.viewer.plt_path or "")
        path, _ = QFileDialog.getOpenFileName(self, "Open Plot Settings File", start, "Plot settings (*.plt)")
        if path:
            self._load_plt(pw, Path(path))

    def reload_plot_settings(self):
        pw = self.plot_window()
        if pw is not None and pw.viewer.plt_path is not None:
            self._load_plt(pw, pw.viewer.plt_path)

    def _load_plt(self, pw, path):
        try:
            layouts = pltfile.read_plt(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Plot Settings", f"Could not read {path}:\n{e}")
            return
        layout = layouts.get(pw.viewer.plot.plotname.lower()) or next(iter(layouts.values()), None)
        if layout:
            pw.viewer.clear_panes()
            pw.viewer.apply_layout(layout)
        pw.viewer.load_notes(pltfile.read_notes(path))
        pw.viewer.plt_path = Path(path)
        self._update_actions()

    def plot_defs_path(self):
        from .settings_dialog import plot_defs_path
        return plot_defs_path()

    def open_plot_defs(self):
        """Plot Settings > Edit Plot Defs File: .func/.param definitions for waveform expressions."""
        path = self.plot_defs_path()
        dlg = QDialog(self)
        dlg.setWindowTitle(str(path))
        lay = QVBoxLayout(dlg)
        ed = QPlainTextEdit()
        f = ed.font()
        f.setFamily("Monospace")
        ed.setFont(f)
        ed.setPlainText(path.read_text(errors="replace") if path.exists() else
                        "* User-defined functions and parameters for waveform expressions, e.g.\n"
                        "* .func Pythag(x,y) {sqrt(x*x+y*y)}\n* .param twopi = 2*pi\n")
        lay.addWidget(ed)
        from PySide6.QtWidgets import QDialogButtonBox
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(640, 420)
        if dlg.exec() == QDialog.Accepted:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(ed.toPlainText())

    def configure_ai(self):
        from .ai_dialog import AiAssistantsDialog
        AiAssistantsDialog(self).exec()

    def start_mcp_host(self):
        """Let MCP bridges (pyltspice-mcp, started by AI assistants) attach to this window."""
        from .mcp_host import McpHost
        self.mcp_host = McpHost(self)
        if not self.mcp_host.start():
            self.mcp_host = None
        return self.mcp_host

    def close_everything(self):
        self.mdi.closeAllSubWindows()

    def arrange_icons(self):
        """Window > Arrange Icons: line up minimized windows along the bottom."""
        x = 0
        for sub in self.mdi.subWindowList():
            if sub.isMinimized():
                sub.move(x, self.mdi.viewport().height() - sub.height())
                x += sub.width()

    def float_window(self):
        """Float Window: move the active window out of the main frame, or back in."""
        w = self.active_widget()
        if w is None:
            return
        if w in self.floating:
            self.floating.remove(w)
            w.setWindowFlags(Qt.Widget)
            self._add_window(w, w.title)
            return
        sub = self.mdi.activeSubWindow()
        if sub is None:
            return
        w.setParent(None)
        self.mdi.removeSubWindow(sub)
        sub.deleteLater()
        w.setWindowFlags(Qt.Window)
        w.setWindowTitle(f"{w.title} - {APP_NAME}")
        w.addActions(list(self.actions.values()))       # keep the shortcuts working out there
        w.installEventFilter(self)
        self.floating.append(w)
        w.destroyed.connect(lambda *_, w=w: w in self.floating and self.floating.remove(w))
        w.resize(900, 600)
        w.show()
        self._update_actions()

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.WindowActivate and obj in getattr(self, "floating", []):
            self._update_actions()
        return super().eventFilter(obj, ev)

    @staticmethod
    def _doc_icon(widget):
        return ("schematic_doc" if isinstance(widget, SchematicWindow) else
                "waveform_doc" if isinstance(widget, PlotWindow) else "netlist")

    def refresh_appearance(self):
        """Redraw icons and toolbar tints for the current palette (light/dark switch)."""
        from .appearance import is_dark
        self._dark_icons = is_dark()
        for a in self.actions.values():
            if getattr(a, "icon_name", None):
                a.setIcon(icons.icon(a.icon_name))
        for sub in self.mdi.subWindowList():
            sub.setWindowIcon(icons.icon(self._doc_icon(sub.widget())))
        if hasattr(self, "sim_banner") and self.sim_banner.isVisible():
            self.sim_banner.refresh_style()
        if getattr(self, "_hover_active", False):
            self._apply_status_style(hover=True)
        self.apply_toolbar_size()

    def changeEvent(self, ev):
        from PySide6.QtCore import QEvent
        from .appearance import is_dark
        if ev.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange) \
                and getattr(self, "toolbar", None) is not None and is_dark() != self._dark_icons \
                and self.isVisible():           # hidden windows catch up in showEvent
            self.refresh_appearance()
        super().changeEvent(ev)

    def showEvent(self, ev):
        from .appearance import is_dark
        if getattr(self, "toolbar", None) is not None and is_dark() != self._dark_icons:
            self.refresh_appearance()
        super().showEvent(ev)

    def _color_scheme_changed(self, *_):
        """The desktop switched between light and dark while TuxSpice runs."""
        from . import appearance
        from .settings_dialog import get
        appearance.apply(QApplication.instance(), get("operation/app_theme"))

    def apply_settings(self):
        """Push Settings values into open windows."""
        from .settings_dialog import get
        from . import appearance
        appearance.apply(QApplication.instance(), get("operation/app_theme"))
        self.autosaver.apply_settings()
        self.actions["view_grid"].setChecked(get("view/grid"))
        self.actions["view_unconnected"].setChecked(get("drafting/mark_unconnected"))
        self.actions["view_anchors"].setChecked(get("view/mark_anchors"))
        self.apply_toolbar_size()
        self._apply_search_paths()
        from . import render
        render.set_font_settings(get("drafting/font"), get("drafting/font_bold"), get("drafting/font_size"),
                                 get("drafting/pen_thickness"))
        for w in self._all_widgets():
            if isinstance(w, SchematicWindow):
                w.view.show_grid = get("view/grid")
                w.view.reverse_wheel = get("drafting/reverse_wheel")
                w.view.mark_unconnected = get("drafting/mark_unconnected")
                w.view.mark_anchors = get("view/mark_anchors")
                w.doc.undo.setUndoLimit(get("drafting/undo_size")) if w.doc.undo.count() == 0 else None
                w.doc.scene.rebuild()
                w.view.viewport().update()
            elif isinstance(w, PlotWindow):
                w.viewer.apply_settings()
        self.mdi.viewport().update()

    @staticmethod
    def _apply_search_paths():
        """Settings the model layer reads: symbol search paths, subfolder search, pin shorts."""
        from ..model import edit, library
        from .settings_dialog import get, paths
        user = get("paths/user_dir")
        library.set_extra_roots(paths("paths/symbol_paths") + ([str(Path(user).expanduser())] if user else []))
        library.SEARCH_SUBDIRS = not get("paths/no_subdirs")
        edit.ALLOW_PIN_SHORTS = get("drafting/allow_pin_shorts")

    def _all_widgets(self):
        return [s.widget() for s in self.mdi.subWindowList()] + list(getattr(self, "floating", []))


def sw_tools_place_text(sw, cmd):
    from ..model import asc as _asc
    from .tools import PlaceTool
    return PlaceTool(sw, lambda: [_asc.Text(0, 0, "Left", 2, "!" + cmd)], repeat=False,
                     label="SPICE Analysis")
