"""Tests for waveform viewer & plot UX refinements."""
import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QSizePolicy

from pyltspice.sim.rawfile import Plot, Variable
from pyltspice.ui.waveform import (
    WaveformViewer,
    format_cursor_text,
    format_hover_coords,
    format_stats_text,
)


def _tran_plot():
    t = np.linspace(0.0, 2e-3, 401)
    vout = 2.5 + 1.5 * np.sin(2 * np.pi * 1e3 * t)
    i_r1 = vout / 1e3
    return Plot(
        title="tran test",
        plotname="Transient Analysis",
        flags={"real"},
        variables=[
            Variable(0, "time", "time"),
            Variable(1, "v(out)", "voltage"),
            Variable(2, "i(r1)", "current"),
        ],
        data=np.vstack([t, vout, i_r1]),
    )


def _ac_plot():
    f = np.logspace(1, 5, 201)
    s = 2j * np.pi * f
    h = 1.0 / (1.0 + s / (2 * np.pi * 1e3))
    return Plot(
        title="ac test",
        plotname="AC Analysis",
        flags={"complex"},
        variables=[
            Variable(0, "frequency", "frequency"),
            Variable(1, "v(out)", "voltage"),
        ],
        data=np.vstack([f.astype(np.complex128), h]),
    )


def test_format_hover_coords():
    assert format_hover_coords(1.25e-3, 3.3, analysis="tran", xunit="s", yunit="V") == "t = 1.25ms   y = 3.3V"
    assert format_hover_coords(10e3, -3.01, analysis="ac", is_ac=True, xunit="Hz", yunit="dB") == (
        "f = 10kHz   y = -3.01dB"
    )
    assert format_hover_coords(
        10e3, -3.01, analysis="ac", is_ac=True, xunit="Hz", yunit="dB", y2=-45.0, y2unit="°"
    ) == "f = 10kHz   y = -3.01dB   φ = -45°"
    assert format_hover_coords(2.5, 1.2e-3, analysis="dc", xunit="V", yunit="A") == "x = 2.5V   y = 1.2mA"


def test_live_hover_readout_and_crosshair_leave(qapp):
    v = WaveformViewer(_tran_plot(), "tran.raw")
    v.resize(600, 360)
    v.show()
    v.add_trace("V(out)")
    qapp.processEvents()

    pane = v.panes[0]
    seen = []
    v.hover_changed.connect(seen.append)

    vb = pane.plot.getPlotItem().getViewBox()
    scene_pt = vb.mapViewToScene(QPointF(1e-3, 2.5))
    pane._mouse_moved(scene_pt)

    assert pane._hover_vline.isVisible()
    assert pane._hover_hline.isVisible()
    assert v.hover_label.text().startswith("t = ")
    assert "V" in v.hover_label.text()
    assert seen and seen[-1] == v.hover_label.text()

    # Leaving the plot clears the readout and hides the crosshair cleanly
    QApplication.sendEvent(pane.plot.viewport(), QEvent(QEvent.Leave))
    assert not pane._hover_vline.isVisible()
    assert not pane._hover_hline.isVisible()
    assert v.hover_label.text() == ""
    assert seen[-1] == ""
    v.close()


def test_ac_hover_readout_includes_freq_db_and_phase(qapp):
    v = WaveformViewer(_ac_plot(), "ac.raw")
    v.resize(600, 360)
    v.show()
    v.add_trace("V(out)")
    qapp.processEvents()

    pane = v.panes[0]
    vb = pane.plot.getPlotItem().getViewBox()
    scene_pt = vb.mapViewToScene(QPointF(np.log10(1e3), -3.01))
    pane._mouse_moved(scene_pt)

    txt = v.hover_label.text()
    assert "f = " in txt and "Hz" in txt
    assert "dB" in txt
    assert "φ = " in txt and "°" in txt
    v.close()


def test_context_menu_grid_toggle_and_pane_management(qapp):
    v = WaveformViewer(_tran_plot(), "tran.raw")
    v.resize(500, 300)
    v.show()
    pane = v.panes[0]

    # Single pane: Delete This Pane should not be offered
    m1 = v.build_context_menu(pane)
    titles1 = [a.text() for a in m1.actions() if not a.isSeparator()]
    assert "Zoom to Fit" in titles1
    assert any(t.startswith("Add Traces...") for t in titles1)
    assert "Add Plot Pane" in titles1
    assert "Toggle Grid" in titles1
    assert "Delete This Pane" not in titles1

    # Trigger Toggle Grid via menu action
    grid_action = next(a for a in m1.actions() if a.text() == "Toggle Grid")
    assert not v.show_grid and not grid_action.isChecked()
    grid_action.setChecked(True)
    assert v.show_grid
    grid_action.setChecked(False)
    assert not v.show_grid

    # With >1 pane, Delete This Pane is offered
    p2 = v.add_pane()
    m2 = v.build_context_menu(p2)
    titles2 = [a.text() for a in m2.actions() if not a.isSeparator()]
    assert "Delete This Pane" in titles2
    v.close()


def test_zoom_to_fit_and_interactive_trace_labels(qapp):
    v = WaveformViewer(_tran_plot(), "tran.raw")
    v.resize(500, 300)
    v.show()
    pane = v.panes[0]

    # Size policy must remain Ignored/Fixed so test_extras.py stays green
    sp = pane.labels.sizePolicy()
    assert sp.horizontalPolicy() == QSizePolicy.Ignored
    assert sp.verticalPolicy() == QSizePolicy.Fixed
    assert pane.labels.cursor().shape() == Qt.ArrowCursor

    v.add_trace("V(out)")
    qapp.processEvents()
    assert pane.labels.cursor().shape() == Qt.PointingHandCursor

    vb = pane.plot.getPlotItem().getViewBox()
    vb.setRange(xRange=(0.5e-3, 1.0e-3), yRange=(2.0, 3.0), padding=0)
    qapp.processEvents()
    (x0, x1), _ = vb.viewRange()
    assert x1 - x0 < 1e-3

    v.autorange()
    qapp.processEvents()
    (fx0, fx1), _ = vb.viewRange()
    assert fx1 - fx0 > 1.8e-3
    v.close()


def test_stats_and_cursor_clipboard_formatting(qapp):
    v = WaveformViewer(_tran_plot(), "tran.raw")
    v.resize(500, 300)
    v.show()
    v.add_trace("V(out)")
    qapp.processEvents()

    pane = v.panes[0]
    trace = pane.traces[0]
    s = v._stats(trace)
    assert s is not None
    assert s["avg"] == pytest.approx(2.5, abs=0.05)
    assert s["min"] == pytest.approx(1.0, abs=0.02)
    assert s["max"] == pytest.approx(4.0, abs=0.02)
    assert s["pp"] == pytest.approx(3.0, abs=0.04)
    assert s["delta"] == pytest.approx(2e-3, rel=0.05)

    formatted = format_stats_text(trace.expr, s, pane.bottom.unit, "V")
    assert "Waveform: V(out)" in formatted
    assert "Average:" in formatted
    assert "RMS:" in formatted
    assert "Peak-to-Peak:" in formatted
    assert "Delta:" in formatted

    # stats_box has a working Copy Stats button
    v.stats_box(pane, trace)
    dlg = v._stats_dialog
    bb = dlg.findChild(QDialogButtonBox)
    copy_btn = next(b for b in bb.buttons() if b.text() == "Copy Stats")
    copy_btn.click()
    assert "Waveform: V(out)" in QApplication.clipboard().text()
    assert "Peak-to-Peak:" in QApplication.clipboard().text()
    dlg.close()

    # CursorReadout has a working Copy Stats button
    v.attach_cursor(trace, 1)
    v.attach_cursor(trace, 2)
    cursor_txt = format_cursor_text(v)
    assert "Cursor 1 (V(out))" in cursor_txt
    assert "Cursor 2 (V(out))" in cursor_txt
    assert "Diff (Cursor2 - Cursor1)" in cursor_txt
    v.readout.copy_btn.click()
    assert QApplication.clipboard().text() == cursor_txt
    v.close()


def test_trace_menu_opens_at_cursor(qapp):
    from unittest import mock
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu

    v = WaveformViewer(_tran_plot(), "tran.raw")
    v.resize(500, 300)
    v.show()
    v.add_trace("V(out)")
    qapp.processEvents()

    pane = v.panes[0]
    trace = pane.traces[0]
    seen = []

    class _FakeMenu(QMenu):
        def exec(self, pos=None, *a, **kw):
            seen.append(pos)
            return None

    with mock.patch("pyltspice.ui.waveform.QCursor.pos", return_value=QPoint(321, 123)), \
            mock.patch("pyltspice.ui.waveform.QMenu", _FakeMenu):
        v.trace_menu(pane, trace)
    assert seen == [QPoint(321, 123)]
    v.close()


def test_duty_cycle_measurement_and_display(qapp):
    from PySide6.QtWidgets import QLabel
    # 4 periods of 25% duty square wave + a flat 3.3V DC trace
    t = np.linspace(0.0, 4e-3, 4001)
    pwm = np.where((t % 1e-3) < 0.25e-3, 5.0, 0.0)
    dc = np.full_like(t, 3.3)
    p = Plot("pwm", "Transient Analysis", {"real"}, [
        Variable(0, "time", "time"),
        Variable(1, "v(pwm)", "voltage"),
        Variable(2, "v(dc)", "voltage"),
    ])
    p.data = np.vstack([t, pwm, dc])

    v = WaveformViewer(p, "pwm.raw")
    v.resize(500, 300)
    v.show()
    v.add_trace("V(pwm)")
    v.add_trace("V(dc)")
    qapp.processEvents()

    pane = v.panes[0]
    pane.plot.getPlotItem().getViewBox().setXRange(0, 4e-3, padding=0)
    qapp.processEvents()

    s_pwm = v._stats(pane.traces[0])
    assert s_pwm["duty"] == pytest.approx(25.0, abs=0.5)
    txt = format_stats_text("V(pwm)", s_pwm, "s", "V")
    assert "Duty Cycle: 25." in txt

    v.stats_box(pane, pane.traces[0])
    labels = [w.text() for w in v._stats_dialog.findChildren(QLabel)]
    assert "Duty Cycle:" in labels
    v._stats_dialog.close()

    s_dc = v._stats(pane.traces[1])
    assert s_dc["duty"] is None
    assert "Duty Cycle:" not in format_stats_text("V(dc)", s_dc, "s", "V")
    v.close()
