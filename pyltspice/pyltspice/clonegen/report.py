"""Overlay plots of LTspice (original) and ngspice (clone) waveforms, rendered offscreen."""
import os

import numpy as np


def plot_compare(lt, tx, names, png, title="", t0=0.0, t1=None):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import pyqtgraph as pg
    from pyqtgraph.exporters import ImageExporter
    from pyqtgraph.Qt import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    pg.setConfigOptions(antialias=True, background="w", foreground="k")
    win = pg.GraphicsLayoutWidget()
    win.resize(1100, 230 * len(names))
    t1 = t1 or (lt.t[-1] if len(lt.t) else 1)
    for k, n in enumerate(names):
        p = win.addPlot(row=k, col=0, title=(title + "  " if k == 0 else "") + n)
        p.addLegend(offset=(5, 5))
        for w, color, label in ((lt, (30, 90, 200), "LTspice"), (tx, (220, 60, 30), "clone")):
            v = w(n)
            if v is None or not len(w.t):
                continue
            m = (w.t >= t0) & (w.t <= t1)
            t, y = w.t[m], v[m]
            if len(t) > 20000:          # min/max decimation keeps switching envelopes visible
                idx = np.linspace(0, len(t), 10001).astype(int)
                tt = np.repeat(t[idx[:-1]], 2)
                yy = np.ravel([[y[a:b].min(), y[a:b].max()] if b > a else [y[a], y[a]]
                               for a, b in zip(idx[:-1], idx[1:])])
                t, y = tt, yy
            p.plot(t * 1e3, y, pen=pg.mkPen(color, width=1), name=label)
        p.setLabel("bottom", "ms")
    win.show()
    app.processEvents()
    ImageExporter(win.scene()).export(str(png))
    win.close()
