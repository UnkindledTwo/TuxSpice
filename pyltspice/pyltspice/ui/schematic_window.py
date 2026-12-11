"""MDI child showing one schematic, with editing modes, editors and probing."""
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox, QVBoxLayout, QWidget
from shiboken6 import isValid

from ..model import asc
from ..model.asy import WINDOW_ATTR
from ..model.geometry import TextFrame, apply, orient_matrix
from ..model.netlist import child_sheet, spice_name, symbol_pins
from . import dialogs, tools
from .document import SchematicDocument
from .render import text_bounds
from .schematic_view import SchematicView


_FALLBACK_DESCRIPTIONS = {
    "res": "Resistor",
    "res2": "Resistor",
    "cap": "Capacitor",
    "polcap": "Polarized Capacitor",
    "ind": "Inductor",
    "ind2": "Inductor",
    "voltage": "Independent Voltage Source",
    "current": "Independent Current Source",
    "diode": "Diode",
    "led": "Light Emitting Diode",
    "zener": "Zener Diode",
    "schottky": "Schottky Diode",
    "varactor": "Varactor Diode",
    "npn": "NPN Bipolar Transistor",
    "npn2": "NPN Bipolar Transistor",
    "npn3": "NPN Bipolar Transistor",
    "npn4": "NPN Bipolar Transistor",
    "pnp": "PNP Bipolar Transistor",
    "pnp2": "PNP Bipolar Transistor",
    "pnp3": "PNP Bipolar Transistor",
    "pnp4": "PNP Bipolar Transistor",
    "nmos": "N-Channel MOSFET",
    "nmos4": "N-Channel MOSFET (4-Terminal)",
    "pmos": "P-Channel MOSFET",
    "pmos4": "P-Channel MOSFET (4-Terminal)",
    "njf": "N-Channel JFET",
    "pjf": "P-Channel JFET",
    "mesfet": "MESFET Transistor",
    "sw": "Voltage-Controlled Switch",
    "csw": "Current-Controlled Switch",
    "bv": "Behavioral Voltage Source",
    "bi": "Behavioral Current Source",
    "bi2": "Behavioral Current Source",
    "e": "Voltage-Controlled Voltage Source",
    "e2": "Voltage-Controlled Voltage Source",
    "g": "Voltage-Controlled Current Source",
    "g2": "Voltage-Controlled Current Source",
    "f": "Current-Controlled Current Source",
    "h": "Current-Controlled Voltage Source",
    "tline": "Lossless Transmission Line",
    "ltline": "Lossy Transmission Line",
    "opamp": "Ideal Operational Amplifier",
    "opamp2": "Operational Amplifier",
}


class SchematicWindow(QWidget):
    status = Signal(str)
    hover_changed = Signal(str)
    coords_changed = Signal(str)
    probed = Signal(str)          # expression to plot
    title_changed = Signal()
    mode_changed = Signal()       # editing mode or carry state changed (Rotate/Mirror enabling)

    def __init__(self, doc: SchematicDocument, main):
        super().__init__()
        self.doc = doc
        self.main = main
        self.cursors = main.cursors
        self.view = SchematicView(doc.scene)
        from .settings_dialog import get
        self.view.show_grid = get("view/grid")
        self.view.reverse_wheel = get("drafting/reverse_wheel")
        self.view.mark_unconnected = get("drafting/mark_unconnected")
        self.view.mark_anchors = get("view/mark_anchors")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        self.tool = None
        self.sim_plot = None          # rawfile.Plot of the last run
        self.probe_ref = None         # View > Set Probe Reference: voltages are probed against it
        self.hier_root = None         # top-level SchematicWindow owning the simulation
        self.hier_path = ()           # SPICE instance path from hier_root, e.g. ("X1", "X2")
        self.hier_port_map = {}       # local net name (lower) -> resolved net in hier_root's sim
        self._hier_root_hooked = None
        self._pick_ref = False
        self._last_hover = ""
        self.set_tool(None)
        doc.changed.connect(self.title_changed)
        doc.scene.changed_model.connect(lambda: self.set_hover(""))
        doc.undo.cleanChanged.connect(lambda _: self.title_changed.emit())
        self.view.mouse_moved.connect(self._mouse_moved)
        self.view.mouse_left.connect(lambda: self.set_hover(""))
        self.view.zoom_changed.connect(self._zoom_changed)
        self.view.files_dropped.connect(lambda files: main.open_dropped(files, self))
        self._last_xy = (0, 0)
        self.setAttribute(Qt.WA_DeleteOnClose)

    # -- window identity
    @property
    def title(self):
        base = self.doc.title + ("*" if self.doc.modified else "")
        if self.hier_path:
            return f"{base} ({':'.join(self.hier_path)})"
        return base

    # LTspice opens an empty sheet zoomed so a resistor is about 190 px tall
    NEW_SHEET_SCALE = 2.3

    def showEvent(self, ev):
        super().showEvent(ev)
        if not getattr(self, "_fitted", False):
            self._fitted = True
            if self.doc.sch.items:
                self.view.zoom_to_fit()
            else:
                self.view.resetTransform()
                self.view.scale(self.NEW_SHEET_SCALE, self.NEW_SHEET_SCALE)
                self.view.centerOn(0, 0)
            self._emit_coords()

    def _emit_coords(self):
        x, y = self._last_xy
        pct = round(self.view.transform().m11() * 100)
        self.coords_changed.emit(f"X: {x}  Y: {y}  |  {pct}%")

    def _zoom_changed(self, _scale):
        self._emit_coords()

    def _mouse_moved(self, x, y):
        sp = self.view.snap(QPointF(x, y))
        self._last_xy = (int(sp.x()), int(sp.y()))
        self._emit_coords()
        if self.tool and self.tool.status:
            self.status.emit(self.tool.status)

    def set_hover(self, text: str):
        if text != self._last_hover:
            self._last_hover = text
            self.hover_changed.emit(text)

    def component_hover_text(self, inst: asc.SymbolInst) -> str:
        """Concise flavor text for a hovered component: 'Ref · Value — Description'."""
        sym = self.doc.lib.get(inst.symbol, self.doc.local_dirs)
        base = inst.symbol.replace("\\\\", "/").replace("\\", "/").rsplit("/", 1)[-1]
        ref = inst.name.strip()
        val = (
            inst.attrs.get("Value")
            or (sym.attrs.get("Value") if sym else "")
            or inst.attrs.get("Value2")
            or (sym.attrs.get("Value2") if sym else "")
            or base
        )
        val = " ".join(str(val).split())
        if ref and val and val != ref:
            header = f"{ref} · {val}"
        else:
            header = ref or val or base
        desc = (
            inst.attrs.get("Description")
            or (sym.attrs.get("Description") if sym else "")
            or ""
        )
        desc = " ".join(str(desc).split())
        if not desc:
            desc = _FALLBACK_DESCRIPTIONS.get(base.lower(), "")
        if not desc and sym is not None and sym.symbol_type.upper() == "BLOCK":
            desc = "Hierarchical Subcircuit Block"
        return f"{header} — {desc}" if desc else header

    # -- modes
    def set_tool(self, tool):
        self.set_hover("")
        if self.tool is not None:
            self.tool.deactivate()
        self.tool = tool or tools.IdleTool(self)
        self.view.tool = self.tool
        self.tool.activate()
        self.view.viewport().update()
        self.status.emit(self.tool.status or "")
        self.mode_changed.emit()

    def start_zoom_area(self):
        self.set_tool(tools.ZoomAreaTool(self))

    def find_text(self, text) -> int:
        """Highlight objects whose name, attributes, label or text contain `text` (case-insensitive)."""
        from ..model import asc
        needle = text.lower()
        hits = []
        for o in self.doc.sch.items:
            if isinstance(o, asc.SymbolInst):
                fields = [o.symbol, *o.attrs.values()]
            elif isinstance(o, asc.Flag):
                fields = [o.name]
            elif isinstance(o, asc.Text):
                fields = [o.text]
            else:
                continue
            if any(needle in str(f).lower() for f in fields):
                hits.append(o)
        self.doc.scene.set_highlight(hits)
        return len(hits)

    def start_wire(self):
        self.set_tool(tools.WireTool(self))

    def start_draw(self, kind):
        self.set_tool(tools.DrawTool(self, kind))

    def start_delete(self):
        self.set_tool(tools.DeleteTool(self))

    def start_move(self, mode="move"):
        self.set_tool(tools.MoveTool(self, mode))

    def start_paste(self):
        objs = tools.clipboard_objects()
        if objs:
            self._bring_local_symbols(objs, tools.clipboard_source_dirs())
            self.set_tool(tools.PasteTool(self, objs))

    def _bring_local_symbols(self, objs, source_dirs):
        """Pasted parts whose symbols lived next to the source schematic: copy those .asy files
        (and a hierarchical block's .asc) next to this one, or, while this schematic is
        untitled, search the source folders too."""
        import shutil
        lib, here = self.doc.lib, self.doc.local_dirs
        missing = {}
        for o in objs:
            if isinstance(o, asc.SymbolInst) and lib.find(o.symbol, here) is None:
                src = lib.find(o.symbol, source_dirs)
                if src is not None and any(src.parent == Path(d) or Path(d) in src.parents for d in source_dirs):
                    missing[src.name.lower()] = src
        if not missing:
            return
        if self.doc.sch.path is None:
            self.doc.sch.extra_dirs = list(getattr(self.doc.sch, "extra_dirs", [])) + \
                [d for d in source_dirs if d not in getattr(self.doc.sch, "extra_dirs", [])]
        else:
            dest = self.doc.sch.path.parent
            names = ", ".join(sorted(p.name for p in missing.values()))
            if QMessageBox.question(self, "Paste", f"The pasted parts use symbols from another folder: {names}\n\n"
                                    f"Copy them to {dest}?") != QMessageBox.Yes:
                return
            for src in missing.values():
                for f in (src, src.with_suffix(".asc")):
                    if f.exists() and not (dest / f.name).exists():
                        shutil.copy2(f, dest / f.name)
        lib._cache.clear()
        self.doc.scene.rebuild()

    def place_symbol(self, symbol_name, attrs=None, label="Place Component"):
        sym = self.doc.lib.get(symbol_name, self.doc.local_dirs)
        if sym is None:
            QMessageBox.warning(self, "Component", f"Could not find symbol {symbol_name}")
            return

        def factory():
            # LTspice places with the symbol origin at the cursor, snapped to the grid
            inst = asc.SymbolInst(symbol_name, 0, 0, "R0", {}, dict(attrs or {}))
            return [inst]
        self.set_tool(tools.PlaceTool(self, factory, repeat=True, label=label))

    def place_ground(self):
        self.set_tool(tools.LabelPlaceTool(self, lambda: [asc.Flag(0, 0, "0")], repeat=True, label="Place GND"))

    def place_data_flag(self):
        self.set_tool(tools.PlaceTool(self, lambda: [asc.DataFlag(0, 0, '""')], repeat=True,
                                      label="Place .op Data Label"))

    def place_label(self):
        dlg = dialogs.NetLabelDialog(self)
        dlg.set_names([f.name for f in self.doc.sch.flags if f.name != "0"])
        if dlg.exec() != QDialog.Accepted:
            return
        proto = asc.Flag(0, 0, "N")
        dlg.apply_to(proto)
        self.set_tool(tools.LabelPlaceTool(self, lambda: [asc.Flag(0, 0, proto.name, proto.iopin)],
                                           repeat=True, label="Label Net"))

    def place_label_at(self, pos: QPointF):
        """Prompt for a net name and attach it directly to the wire/pin nearest `pos`."""
        snapped, _ = self.view.snap_net(pos)
        dlg = dialogs.NetLabelDialog(self)
        dlg.set_names([f.name for f in self.doc.sch.flags if f.name != "0"])
        if dlg.exec() != QDialog.Accepted:
            return
        flag = asc.Flag(int(snapped.x()), int(snapped.y()), "N")
        dlg.apply_to(flag)
        self.doc.begin()
        self.doc.sch.items.append(flag)
        self.doc.commit("Label Net")

    def place_text(self, directive=False):
        dlg = dialogs.TextDialog(self, directive=directive)
        if dlg.exec() != QDialog.Accepted:
            return
        t = dlg.result_text()
        if len(t.text) <= 1:
            return
        self.set_tool(tools.PlaceTool(self, lambda: [asc.Text(0, 0, t.just, t.size, t.text)],
                                      repeat=False, label="Text"))

    def rotate_or_mirror(self, mirror=False):
        """Ctrl+R / Ctrl+E outside of a carry: forwarded to the active tool."""
        from PySide6.QtGui import QKeyEvent
        if hasattr(self.tool, "orient"):
            self.tool.orient(mirror)
            return
        key = Qt.Key_E if mirror else Qt.Key_R
        ev = QKeyEvent(QKeyEvent.KeyPress, key, Qt.ControlModifier)
        self.tool.key(self.view, ev)

    # -- editing objects (right-click)
    def edit_object(self, obj, ctrl=False, at=None):
        if isinstance(obj, asc.SymbolInst):
            self.edit_symbol(obj, ctrl, at)
        elif isinstance(obj, asc.Text):
            dlg = dialogs.TextDialog(self, obj)
            if dlg.exec() == QDialog.Accepted:
                self.doc.begin()
                new = dlg.result_text(obj.x, obj.y)
                obj.just, obj.size, obj.text = new.just, new.size, new.text
                self.doc.commit("Edit Text")
        elif isinstance(obj, asc.Flag):
            dlg = dialogs.NetLabelDialog(self, obj)
            dlg.set_names([f.name for f in self.doc.sch.flags if f.name != "0"])
            if dlg.exec() == QDialog.Accepted:
                self.doc.begin()
                dlg.apply_to(obj)
                self.doc.commit("Edit Label")
        elif isinstance(obj, asc.Wire):
            extra = [("Label Net Here...", lambda p=at: self.place_label_at(p))] if at is not None else None
            self.context_menu(self.cursor().pos(), extra_top=extra)

    def _attr_window_at(self, inst, sym, at):
        """Which displayed attribute (Value, InstName...) lies under the mouse."""
        if at is None or sym is None:
            return None
        m = orient_matrix(inst.orient)
        windows = dict(sym.windows)
        windows.update(inst.windows)
        item = self.doc.scene.item_of.get(id(inst))
        for idx, w in windows.items():
            key = WINDOW_ATTR.get(idx)
            if key is None or w.just == "Invisible":
                continue
            text = item.attr_value(key) if item else ""
            if not text:
                continue
            x, y = apply(m, w.x, w.y)
            r = text_bounds(x + inst.x, y + inst.y, TextFrame.from_just(w.just).transformed(m), w.size, text)
            if r.adjusted(-2, -2, 2, 2).contains(at):
                return key
        return None

    def edit_symbol(self, inst, ctrl=False, at=None):
        sym = self.doc.lib.get(inst.symbol, self.doc.local_dirs)
        key = self._attr_window_at(inst, sym, at)
        prefix = (inst.attrs.get("Prefix") or (sym.prefix if sym else "X"))[:1].upper()
        base = inst.symbol.replace("\\\\", "/").replace("\\", "/").split("/")[-1].lower()
        self.doc.begin()
        accepted = False
        self.status.emit(f"Editing component: {inst.name}")
        if ctrl:
            dlg = dialogs.AttributeEditor(self, inst, sym)
            if dlg.exec() == QDialog.Accepted:
                dlg.apply()
                accepted = True
        elif key is not None:
            # Expert mode: right-click on the text itself edits that attribute
            cur = inst.attrs.get(key, sym.attrs.get(key, "") if sym else "")
            label = f"Enter new {key} for {inst.name}" if key != "InstName" else "Enter new instance name"
            text, ok = QInputDialog.getText(self, inst.name, label, text=cur)
            if ok:
                inst.attrs[key] = text
                accepted = True
        elif prefix in "RCL" and base in ("res", "res2", "cap", "polcap", "ind", "ind2"):
            dlg = dialogs.RLCDialog(self, inst, prefix, sym)
            if dlg.exec() == QDialog.Accepted:
                dlg.apply()
                accepted = True
        elif prefix in "VI" and base in ("voltage", "current"):
            # LTspice first shows a small DC editor; Advanced (or a non-DC value) opens the full one
            full = not dialogs.SimpleSourceDialog.handles(inst)
            if not full:
                dlg = dialogs.SimpleSourceDialog(self, inst, current=prefix == "I")
                if dlg.exec() == QDialog.Accepted:
                    dlg.apply()
                    accepted = True
                    full = dlg.advanced
            if full:
                dlg = dialogs.VoltageSourceDialog(self, inst, current=prefix == "I")
                dialogs.popup_at_cursor(dlg)
                if dlg.exec() == QDialog.Accepted:
                    dlg.apply()
                    accepted = True
        else:
            dlg = dialogs.AttributeEditor(self, inst, sym, pick=dialogs.DEVICE_SYMBOLS.get(base))
            if dlg.exec() == QDialog.Accepted:
                dlg.apply()
                accepted = True
        self.status.emit("")
        if accepted:
            self.doc.commit("Edit Component")
        else:
            self.doc.abort()

    def context_menu(self, global_pos, extra_top=None):
        """Right-click on empty paper (or wire): LTspice's schematic menu (see ui/menus.py)."""
        self.main.context_menu("schematic", global_pos, extra_top=extra_top)

    # -- hierarchy
    def set_hier_context(self, root, hier_path, port_nets=None):
        """Attach this sheet to a parent simulation for cross-probing inside a block instance."""
        port_nets = port_nets or {}
        port_map = {}
        conn = self.doc.scene.conn
        for f in self.doc.sch.flags:
            if f.name != "0" and f.name.lower() in port_nets:
                target = port_nets[f.name.lower()]
                port_map[f.name.lower()] = target
                if conn is not None:
                    cnet = conn.net_at(f.x, f.y)
                    if cnet and cnet != "0":
                        port_map[cnet.lower()] = target
        self.hier_root = root
        self.hier_path = tuple(hier_path)
        self.hier_port_map = port_map
        self.sim_plot = root.sim_plot if (root is not None and isValid(root)) else None
        self._op_vectors_for = None
        if root is not None and isValid(root) and root.doc.scene.op_values:
            self.sync_op_values(root.doc.scene.op_values)
        elif self.doc.scene.op_values:
            self.doc.scene.op_values = {}
            self.doc.scene.rebuild()
        if root is not None and isValid(root) and self._hier_root_hooked is not root:
            self._hier_root_hooked = root
            root.destroyed.connect(lambda *_, w=self: isValid(w) and w.clear_hier_context())
        self.title_changed.emit()

    def clear_hier_context(self):
        """Detach from a closed parent schematic so this sheet acts standalone again."""
        self.hier_root = None
        self.hier_path = ()
        self.hier_port_map = {}
        self._hier_root_hooked = None
        self.sim_plot = None
        self._op_vectors_for = None
        if not isValid(self) or not isValid(self.doc.scene) or not isValid(self.doc.undo):
            return
        if self.doc.scene.op_values:
            self.doc.scene.op_values = {}
            self.doc.scene.rebuild()
        self.title_changed.emit()

    def sync_op_values(self, root_values: dict):
        """Populate local .op values from the root simulation (for hover hints and DataFlags)."""
        merged = dict(root_values)
        conn = self.doc.scene.conn
        if conn is not None:
            for net in set(conn.net_of_point.values()):
                if not net or net == "0":
                    continue
                resolved = self.resolve_net(net)
                if resolved == "0":
                    merged[f"v({net})".lower()] = 0.0
                elif resolved:
                    val = root_values.get(f"v({resolved})".lower())
                    if val is not None:
                        merged[f"v({net})".lower()] = val
        self.doc.scene.op_values = merged
        self.doc.scene.rebuild()

    def resolve_net(self, net: str | None) -> str | None:
        """Map a local net name on this sheet to its vector name in the root simulation."""
        if not net or net == "0" or not self.hier_path:
            return net
        mapped = self.hier_port_map.get(net.lower())
        if mapped is not None:
            return mapped
        if net.upper().startswith("$G_"):
            return net
        return ":".join(p.lower() for p in self.hier_path) + ":" + net

    def _resolve_device(self, prefix: str, name: str) -> str:
        """Map a local device name to ngspice's flattened subcircuit device name (lt_name form)."""
        if not self.hier_path:
            return name
        return f"{prefix}:{':'.join(p.upper() for p in self.hier_path)}:{name}"

    def descend(self, inst):
        """Open the schematic behind a hierarchical block (same name .asc), attaching the
        parent simulation context for cross-probing."""
        sym = self.doc.lib.get(inst.symbol, self.doc.local_dirs)
        p = child_sheet(inst, sym, self.doc.local_dirs)
        if p is None:
            name = inst.symbol.replace("\\\\", "/").replace("\\", "/").split("/")[-1]
            for d in self.doc.local_dirs:
                cand = Path(d) / f"{name}.asc"
                if cand.exists():
                    p = cand
                    break
        if p is None:
            return
        iname = spice_name(inst, sym)
        child_path = self.hier_path + (iname,)
        port_nets = {}
        if sym is not None and self.doc.scene.conn is not None:
            for pr in symbol_pins(inst, sym):
                pnet = self.doc.scene.conn.net_at(*pr.point)
                if pnet is not None:
                    port_nets[pr.pin.name.lower()] = self.resolve_net(pnet)
        root = self.hier_root if (self.hier_root is not None and isValid(self.hier_root)) else self
        self.main.descend_schematic(p, root, child_path, port_nets)

    # -- probing
    def probe_active(self):
        return self.sim_plot is not None

    def pick_probe_reference(self):
        self._pick_ref = True
        self.status.emit("Click on the node to use as the probe reference (ground resets it).")

    def probe(self, pos, objs, alt=False):
        if self._pick_ref:
            self._pick_ref = False
            ref, self.probe_ref = self.probe_ref, None
            expr = self.probe_expr(pos, objs)
            self.probe_ref = ref
            if expr and expr.upper().startswith("V(") and "," not in expr:
                self.probe_ref = expr[2:-1]
                self.status.emit(f"Probe reference: {self.probe_ref}")
            else:
                self.probe_ref = None
                self.status.emit("Probe reference: ground")
            return
        expr = self.probe_expr(pos, objs, alt)
        if expr:
            self.probed.emit(expr)

    def probe_hint(self, obj) -> str:
        """Status bar text while hovering with a probe, worded like LTspice's."""
        from ..sim.spicenum import fmt
        if isinstance(obj, asc.Wire):
            pos = QPointF(obj.x1, obj.y1)
        else:
            pos = QPointF(obj.x, obj.y)
        expr = self.probe_expr(pos, [obj])
        if not expr:
            return ""
        v = self._op_value(expr)
        if isinstance(obj, asc.SymbolInst):
            text = f"Left-click to plot {expr}.  Right click to edit."
            if v is not None:
                text += f"  DC operating point: {expr} = {fmt(v, 'A', 4)}"
            return text
        text = f"Click to plot {expr.upper()}."
        if v is not None:
            text += f"  DC operating point: {expr} = {fmt(v, 'V', 4)}"
        return text

    def _op_value(self, expr):
        """Operating-point value for the hover hint: from a .op run, else the first point of
        the last run (LTspice reports the transient's starting operating point)."""
        v = self.doc.scene.op_values.get(expr.lower())
        if v is not None:
            return v
        plot = self.sim_plot
        if plot is None or plot.is_complex or plot.data is None or not plot.data.shape[1]:
            return None
        if getattr(self, "_op_vectors_for", None) is not plot:
            from ..sim.vectors import VectorSet
            self._op_vectors, self._op_vectors_for = VectorSet(plot), plot
        y = self._op_vectors.get(expr)
        return None if y is None else float(y[0].real)

    def probe_expr(self, pos, objs, alt=False):
        expr = None
        sym_hit = next((o for o in objs if isinstance(o, asc.SymbolInst)), None)
        if sym_hit is not None:
            sym = self.doc.lib.get(sym_hit.symbol, self.doc.local_dirs)
            prefix = (sym_hit.attrs.get("Prefix") or (sym.prefix if sym else "X"))[:1].upper()
            name = sym_hit.name.upper()
            if name and name[0] != prefix:
                name = prefix + name
            dev = self._resolve_device(prefix, name)
            if prefix == "Q":
                expr = f"Ic({dev})"
            elif prefix in "MJ":
                expr = f"Id({dev})"
            elif prefix in "RCLVIDBEFGH":
                expr = f"I({dev})"
            if alt and expr and sym is not None and len(sym.pins) == 2:
                pins = symbol_pins(sym_hit, sym)
                n = [self.resolve_net(self.doc.scene.conn.net_at(*p.point))
                     for p in sorted(pins, key=lambda p: p.pin.order)]
                if n[0] == "0" and n[1] == "0":
                    expr = None
                elif n[0] == "0" and n[1]:
                    expr = f"-V({n[1]})*{expr}"
                elif n[1] == "0" and n[0]:
                    expr = f"V({n[0]})*{expr}"
                elif n[0] and n[1]:
                    expr = f"V({n[0]},{n[1]})*{expr}"
        else:
            p = self.view.snap(pos)
            net = self.doc.scene.conn.net_at(int(p.x()), int(p.y()))
            if net is None:
                for o in objs:
                    if isinstance(o, asc.Wire):
                        net = self.doc.scene.conn.net_at(o.x1, o.y1)
                    elif isinstance(o, asc.Flag):
                        net = self.doc.scene.conn.net_at(o.x, o.y)
                    if net:
                        break
            net = self.resolve_net(net)
            if net and net != "0":
                expr = f"V({net})"
                if self.probe_ref and self.probe_ref.lower() != net.lower():
                    expr = f"V({net},{self.probe_ref})"
        return expr
