"""Example circuits as test benches: run them in LTspice (the encrypted original) and in
ngspice (the clone), and measure what the templates are fitted to."""
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import config
from ..model.asc import load_asc
from ..model.netlist import generate_netlist
from ..sim import spicenum
from . import ltspice, roles


@dataclass
class Example:
    path: Path
    lines: list                 # LTspice-dialect netlist lines (continuations joined)
    inst: int                   # index of the part's X line
    nodes: list                 # instance nodes in SpiceOrder (gaps filled)
    pins: list                  # [(order, name)] of the symbol
    chan_nodes: dict = field(default_factory=dict)   # channel -> {role: node}

    @property
    def text(self):
        return "\n".join(self.lines) + "\n"

    def node(self, role, ch=""):
        return self.chan_nodes.get(ch, {}).get(role) or self.chan_nodes.get("", {}).get(role)

    def elements_on(self, node, prefix=""):
        """(index, tokens) of two-terminal elements touching `node` (R, C, L, D, V, I)."""
        out = []
        for i, l in enumerate(self.lines):
            tok = l.split()
            if len(tok) >= 3 and tok[0][:1].upper() in "RCLDVI" and \
                    tok[0].upper().startswith(prefix.upper()) and node.lower() in (tok[1].lower(), tok[2].lower()):
                out.append((i, tok))
        return out

    def value_of(self, tok):
        return spicenum.parse(tok[3]) if len(tok) > 3 else None

    def gnd_of(self, node, prefix):
        """Value of a `prefix` element from `node` to ground, if there is exactly one."""
        g = {"0", (self.node("gnd") or "0").lower()}
        hits = [t for _, t in self.elements_on(node, prefix)
                if ({t[1].lower(), t[2].lower()} - {node.lower()}) & g]
        return self.value_of(hits[0]) if len(hits) == 1 else None

    def inductor_on(self, node):
        if not node:
            return None
        hits = self.elements_on(node, "L")
        return hits[0][1][0] if hits else None

    def vin_source(self, ch=""):
        vin = self.node("vin", ch)
        if not vin:
            return None
        hits = self.elements_on(vin, "V")
        return hits[0][1][0] if hits else None

    def replace_node_at_pin(self, order, new_node):
        """Disconnect the part's pin `order` from its net and put it on `new_node`."""
        tok = self.lines[self.inst].split()
        tok[order] = new_node
        self.lines[self.inst] = " ".join(tok)
        self.nodes[order - 1] = new_node

    def set_tran(self, tstop, extra=""):
        for i, l in enumerate(self.lines):
            if l.lower().startswith(".tran"):
                self.lines[i] = f".tran 0 {tstop} 0 {extra}".rstrip() + " startup" \
                    if "startup" in l.lower() else f".tran 0 {tstop} {extra}".rstrip()

    def tran_stop(self):
        for l in self.lines:
            if l.lower().startswith(".tran"):
                args = [a for a in l.split()[1:] if spicenum.parse(a) is not None]
                if args:
                    return spicenum.parse(args[1] if len(args) > 1 else args[0])
        return None

    def add(self, *lines):
        end = next((i for i, l in enumerate(self.lines) if l.lower().startswith(".end")
                    and not l.lower().startswith(".ends")), len(self.lines))
        self.lines[end:end] = list(lines)

    def copy(self):
        return Example(self.path, list(self.lines), self.inst, list(self.nodes), self.pins,
                       {k: dict(v) for k, v in self.chan_nodes.items()})


def load_example(asc: Path, subckt: str, pins) -> Example | None:
    nl = generate_netlist(load_asc(asc))
    lines = []
    for l in nl.text.splitlines():
        if l.startswith("+") and lines:
            lines[-1] += " " + l[1:].strip()
        else:
            lines.append(l)
    nports = max(o for o, _ in pins)
    name = subckt.split()[0].lower()
    for i, l in enumerate(lines):
        tok = l.split()
        if tok and tok[0][:1].upper() == "X" and len(tok) > nports + 1 and \
                tok[nports + 1].lower() == name:
            ex = Example(asc, lines, i, tok[1:nports + 1], pins)
            chans, _ = roles.map_pins(pins)
            for ch, rmap in chans.items():
                cmap = {}
                for r, o in rmap.items():
                    nd = ex.nodes[o[0] - 1]
                    if r == "vin" and len(o) > 1:
                        for ord_i in o:
                            cand = ex.nodes[ord_i - 1]
                            if ex.elements_on(cand, "V"):
                                nd = cand
                                break
                    cmap[r] = nd
                ex.chan_nodes[ch] = cmap
            return ex
    return None


def ltspice_ascii(text: str) -> str:
    return text.replace("µ", "u").replace("§", "")


def saves(ex: Example):
    nodes = {n for n in ex.nodes if n.lower() not in ("0",) and not n.upper().startswith("NC_")}
    for rmap in ex.chan_nodes.values():
        sw = rmap.get("sw")
        if sw and sw.lower() != "0":
            nodes.add(sw)
    isaves = set()
    for n in list(nodes):
        for _, tok in ex.elements_on(n, "L"):
            isaves.add(tok[0])
            other = tok[2] if tok[1].lower() == n.lower() else tok[1]
            if other.lower() != "0":
                nodes.add(other)
    vsrc = ex.vin_source()
    if vsrc:
        isaves.add(vsrc)
    for l in ex.lines:
        tok = l.split()
        if tok and tok[0].lower() == "rclone_ovl":
            isaves.add(tok[0])
    return [f"V({n})" for n in sorted(nodes)] + [f"I({d})" for d in sorted(isaves)]


@dataclass
class Waves:
    t: np.ndarray
    sig: dict                   # lower-case name -> values
    ok: bool = True
    log: str = ""
    seconds: float = 0.0

    def __call__(self, name):
        return self.sig.get(name.lower())

    def v(self, node):
        return None if node is None else (np.zeros_like(self.t) if node == "0" else self(f"V({node})"))


def _waves(plot, names, ok, log, secs):
    if plot is None:
        return Waves(np.zeros(0), {}, False, log, secs)
    sig = {}
    for n in names:
        v = plot.get(n)
        if v is None:
            v = plot.get(n.lower())
        if v is not None:
            sig[n.lower()] = np.real(v)
    return Waves(plot.x.copy(), sig, ok, log, secs)


_STD_LIBS = (("D", "standard.dio"), ("Q", "standard.bjt"), ("M", "standard.mos"), ("J", "standard.jft"))


def run_lt(ex: Example, timeout=300) -> Waves:
    names = saves(ex)
    e = ex.copy()
    existing = "\n".join(e.lines).lower()
    prefixes = {l.split()[0][:1].upper() for l in e.lines if l.strip() and not l.lstrip().startswith(("*", "."))}
    for pfx, lib in _STD_LIBS:
        if pfx in prefixes and lib not in existing:
            e.add(f".lib {lib}")
    e.add(".save " + " ".join(names))
    r = ltspice.run(ltspice_ascii(e.text), name=ex.path.stem, timeout=timeout)
    return _waves(r.plot("tran"), names, r.ok, r.log, r.seconds)


def run_tux(ex: Example, timeout=300) -> Waves:
    import shutil
    import tempfile
    import threading
    import time
    from ..sim.runner import Cancelled, Simulator
    from ..sim.vectors import lt_name
    names = saves(ex)
    ltspice.RUN_DIR.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="tux-", dir=ltspice.RUN_DIR))
    t0 = time.monotonic()
    try:
        sim = Simulator(ex.text, d / ex.path.stem, [ex.path.parent])
        timer = threading.Timer(timeout, sim.cancel)
        timer.start()
        try:
            r = sim.run()
        except Cancelled:
            return Waves(np.zeros(0), {}, False, f"timeout after {timeout}s", time.monotonic() - t0)
        finally:
            timer.cancel()
        p = next((p for p in r.plots if p.analysis == "tran"), None)
        if p is not None:
            for v in p.variables:
                v.name = lt_name(v.name) or v.name
        return _waves(p, names, r.ok, r.log, time.monotonic() - t0)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- measurements

def window(w: Waves, frac=0.2):
    """Index mask of the last `frac` of the run."""
    return w.t >= w.t[-1] * (1 - frac)


def tavg(t, v, m=None):
    if m is not None:
        t, v = t[m], v[m]
    if len(t) < 2:
        return float(v[0]) if len(v) else float("nan")
    return float(np.trapezoid(v, t) / (t[-1] - t[0]))


def edges(t, v, level):
    """Times of rising crossings of `level`."""
    a = v - level
    i = np.nonzero((a[:-1] < 0) & (a[1:] >= 0))[0]
    return t[i] - a[i] * (t[i + 1] - t[i]) / (a[i + 1] - a[i])


def _schmitt_edges(t_m, sig, lo, hi):
    high = False
    ed = []
    for k in range(len(sig)):
        if not high and sig[k] >= hi:
            if k > 0 and sig[k] != sig[k - 1]:
                ed.append(t_m[k - 1] + (hi - sig[k - 1]) * (t_m[k] - t_m[k - 1]) / (sig[k] - sig[k - 1]))
            else:
                ed.append(t_m[k])
            high = True
        elif high and sig[k] <= lo:
            high = False
    return ed


def _freq_from_edges(ed):
    if len(ed) < 3:
        return 0.0
    dt = np.diff(ed)
    dt = dt[dt > 0]
    return float(1 / np.median(dt)) if len(dt) >= 2 else 0.0


def switching_freq(w: Waves, sw, vin, frac=0.2):
    m = window(w, frac)
    vs, vi = w.v(sw), w.v(vin)
    if vs is None or vi is None:
        return 0.0
    t_m, vs_m = w.t[m], vs[m]
    vin_med = float(np.median(vi[m]))
    # Schmitt-trigger edge detection (0.2*Vin -> 0.8*Vin) rejects DCM LC ringing around Vout
    ed = _schmitt_edges(t_m, vs_m, 0.2 * vin_med, 0.8 * vin_med)
    if len(ed) < 3:
        ed = edges(t_m, vs_m, 0.5 * vin_med)
    return _freq_from_edges(ed)


def switching_freq_iv(w: Waves, vin_src, frac=0.2, vout=None):
    """Switching frequency from -I(V_in) pulses (with fallback to V(vout) AC ripple)."""
    m = window(w, frac)
    t_m = w.t[m]
    if len(t_m) < 5:
        return 0.0
    if vin_src and w(f"I({vin_src})") is not None:
        iv = -w(f"I({vin_src})")[m]
        i_min = float(np.percentile(iv, 5))
        i_pk = float(np.percentile(iv, 99))
        span = i_pk - i_min
        if span > 1e-4:
            ed = _schmitt_edges(t_m, iv, i_min + 0.25 * span, i_min + 0.70 * span)
            if len(ed) < 3:
                ed = edges(t_m, iv, i_min + 0.5 * span)
            f = _freq_from_edges(ed)
            if f > 0:
                return f
    if vout and (vo := w.v(vout)) is not None:
        vo_m = vo[m]
        v_min = float(np.percentile(vo_m, 5))
        v_max = float(np.percentile(vo_m, 95))
        span = v_max - v_min
        if span > 1e-4:
            ed = _schmitt_edges(t_m, vo_m, v_min + 0.25 * span, v_min + 0.75 * span)
            if len(ed) < 3:
                ed = edges(t_m, vo_m, v_min + 0.5 * span)
            f = _freq_from_edges(ed)
            if f > 0:
                return f
    return 0.0


def resample(w: Waves, name, t):
    v = w(name) if not name.upper().startswith("V(") else w(name)
    return None if v is None else np.interp(t, w.t, v)
