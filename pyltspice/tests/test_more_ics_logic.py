"""Verification tests for TuxSpice extended 74HC, CD4000, and DAC0808 models & symbols."""
import numpy as np
import pytest

from pyltspice import config
from pyltspice.model.asy import load_asy
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice


EXT_SYMBOLS = {
    ("74xx", "74HC08"): ["A", "B", "Y", "VCC", "GND"],
    ("74xx", "74HC14"): ["A", "Y", "VCC", "GND"],
    ("74xx", "74HC32"): ["A", "B", "Y", "VCC", "GND"],
    ("74xx", "74HC86"): ["A", "B", "Y", "VCC", "GND"],
    ("74xx", "74HC74"): ["D", "CLK", "_PRE", "_CLR", "Q", "QN", "VCC", "GND"],
    ("74xx", "74HC138"): ["A", "B", "C", "G1", "_G2A", "_G2B",
                          "Y0", "Y1", "Y2", "Y3", "Y4", "Y5", "Y6", "Y7", "VCC", "GND"],
    ("74xx", "74HC595"): ["DS", "SHCP", "STCP", "_MR", "_OE",
                          "Q0", "Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q7S", "VCC", "GND"],
    ("CD4000", "CD40106B"): ["A", "Y", "VDD", "VSS"],
    ("CD4000", "CD4051B"): ["COM", "X0", "X1", "X2", "X3", "X4", "X5", "X6", "X7",
                            "A", "B", "C", "INH", "VDD", "VSS"],
    ("CD4000", "CD4053B"): ["COM", "X0", "X1", "SEL", "INH", "VDD", "VSS"],
    ("CD4000", "CD4040B"): ["CLK", "RST", "Q1", "Q2", "Q3", "Q4", "Q5", "Q6",
                            "Q7", "Q8", "Q9", "Q10", "Q11", "Q12", "VDD", "VSS"],
    ("DataConv", "DAC0808"): ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8",
                              "IOUT", "VREFP", "VREFM", "VCC", "VEE", "GND"],
}


@pytest.mark.parametrize("folder,name,pins", [(f, n, p) for (f, n), p in sorted(EXT_SYMBOLS.items())])
def test_ext_symbols_match_subckt_and_grid(folder, name, pins):
    sym = load_asy(config.BUNDLED_SYM / folder / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name
    assert sym.attrs["Value"] == name
    assert sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_logic_ext.lib"
    assert len(sym.attrs.get("Description", "")) > 15
    ordered = sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))
    assert [p.name for p in ordered] == pins
    for p in ordered:
        assert p.x % 16 == 0 and p.y % 16 == 0, (name, p.name, p.x, p.y)


@pytest.mark.parametrize("vcc", [3.3, 5.0])
def test_74hc_and_or_xor_truth_tables(tmp_path, vcc):
    """74HC08 (AND), 74HC32 (OR), 74HC86 (XOR) truth tables at 3.3 V and 5 V."""
    nl = (f"* 74hc gates {vcc}V\n"
          f"Vcc vcc 0 {vcc}\n"
          f"Va a 0 PWL(0 0 19.9u 0 20u {vcc} 40u {vcc})\n"
          f"Vb b 0 PWL(0 0 9.9u 0 10u {vcc} 19.9u {vcc} 20u 0 29.9u 0 30u {vcc} 40u {vcc})\n"
          f"Xand a b y_and vcc 0 74HC08\n"
          f"Xor  a b y_or  vcc 0 74HC32\n"
          f"Xxor a b y_xor vcc 0 74HC86\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 100n 40u\n.end\n")
    res = Simulator(nl, tmp_path / f"hc_gates_{int(vcc*10)}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    sample_t = [5e-6, 15e-6, 25e-6, 35e-6]
    expected = {
        "y_and": [0, 0, 0, 1],
        "y_or":  [0, 1, 1, 1],
        "y_xor": [0, 1, 1, 0],
    }
    for node, bits in expected.items():
        y = np.real(vs.get(f"V({node})"))
        for ts, bit in zip(sample_t, bits):
            val = float(np.interp(ts, t, y))
            want = vcc if bit else 0.0
            assert abs(val - want) < 0.05 * vcc, (node, ts, val, want)


@pytest.mark.parametrize("model,vdd", [("74HC14", 5.0), ("CD40106B", 10.0), ("CD40106", 10.0)])
def test_schmitt_inverter_hysteresis(tmp_path, model, vdd):
    """74HC14 and CD40106B show distinct Vt+ (~0.60*VCC) and Vt- (~0.38*VCC)."""
    nl = (f"* {model} hysteresis\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vin a 0 PWL(0 0 100u {vdd} 200u 0)\n"
          f"X1 a y vdd 0 {model}\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 100n 200u 0 200n\n.end\n")
    res = Simulator(nl, tmp_path / f"schmitt_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    a = np.real(vs.get("V(a)"))
    y = np.real(vs.get("V(y)"))
    rise_mask = t < 100e-6
    vtp = float(a[rise_mask][int(np.argmax(y[rise_mask] < 0.5 * vdd))])
    fall_mask = t >= 100e-6
    vtn = float(a[fall_mask][int(np.argmax(y[fall_mask] > 0.5 * vdd))])
    assert 0.55 * vdd < vtp < 0.65 * vdd, (model, vtp)
    assert 0.33 * vdd < vtn < 0.43 * vdd, (model, vtn)
    assert vtp - vtn > 0.18 * vdd, (model, vtp, vtn)


@pytest.mark.parametrize("model,vdd", [("74HC14", 5.0), ("CD40106B", 9.0)])
def test_schmitt_rc_relaxation_oscillator(tmp_path, model, vdd):
    """74HC14 and CD40106B self-oscillate in a classic R-C Schmitt relaxation oscillator."""
    # R=10k, C=10n -> RC=100us, T ~ 0.9*RC ~ 90us -> ~11 oscillations in 1 ms
    nl = (f"* {model} RC oscillator\n"
          f"Vdd vdd 0 {vdd}\n"
          f"X1 a y vdd 0 {model}\n"
          f"Rfb y a 10k\n"
          f"Cosc a 0 10n\n"
          f".ic V(a)=0\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 1u 1m 0 1u uic\n.end\n")
    res = Simulator(nl, tmp_path / f"osc_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    y = np.real(vs.get("V(y)"))
    a = np.real(vs.get("V(a)"))
    # Count rising crossings of y through VDD/2
    mid = 0.5 * vdd
    crossings = int(np.sum((y[:-1] < mid) & (y[1:] >= mid)))
    assert crossings >= 6, (model, crossings)
    assert float(np.max(y)) > 0.9 * vdd and float(np.min(y)) < 0.1 * vdd
    assert float(np.max(a)) > 0.55 * vdd and float(np.min(a)) < 0.45 * vdd


def test_74hc74_toggle_and_async_pre_clr(tmp_path):
    """74HC74 toggles on rising CLK (D=QN) and obeys active-LOW async _PRE and _CLR."""
    vcc = 5.0
    nl = (f"* 74hc74 toggle + async pre/clr\n"
          f"Vcc vcc 0 {vcc}\n"
          f"Vclk clk 0 PULSE(0 {vcc} 5u 50n 50n 5u 10u)\n"
          f"Vpre pre 0 PWL(0 {vcc} 42u {vcc} 42.1u 0 45u 0 45.1u {vcc})\n"
          f"Vclr clr 0 PWL(0 {vcc} 52u {vcc} 52.1u 0 55u 0 55.1u {vcc})\n"
          f"X1 qn clk pre clr q qn vcc 0 74HC74\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 50n 60u 0 100n\n.end\n")
    res = Simulator(nl, tmp_path / "hc74").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    q = np.real(vs.get("V(q)"))
    qn = np.real(vs.get("V(qn)"))
    for ts, want_q in [(2e-6, 0), (8e-6, 1), (18e-6, 0), (28e-6, 1), (38e-6, 0)]:
        qv = float(np.interp(ts, t, q))
        qnv = float(np.interp(ts, t, qn))
        assert abs(qv - want_q * vcc) < 0.3, (ts, qv, want_q)
        assert abs(qnv - (1 - want_q) * vcc) < 0.3, (ts, qnv, want_q)
    # Active-LOW _PRE at 42..45 us forces Q=1; active-LOW _CLR at 52..55 us forces Q=0
    assert float(np.interp(44e-6, t, q)) > 4.7
    assert float(np.interp(44e-6, t, qn)) < 0.3
    assert float(np.interp(54e-6, t, q)) < 0.3
    assert float(np.interp(54e-6, t, qn)) > 4.7


def test_74hc138_3_to_8_decoder(tmp_path):
    """74HC138 decodes A,B,C to active-LOW Y0..Y7 when enabled, and all HIGH when disabled."""
    vcc = 5.0
    # 11 intervals of 10 us each:
    # 0..7: enabled (G1=1, _G2A=0, _G2B=0), address 0..7
    # 8: G1=0 (disabled), addr=0
    # 9: _G2A=1 (disabled), addr=0
    # 10: _G2B=1 (disabled), addr=0
    def pwl(bits):
        pts = ["0", f"{vcc if bits[0] else 0}"]
        for i in range(1, len(bits)):
            t0 = i * 10 - 0.1
            t1 = i * 10
            pts += [f"{t0:.1f}u", f"{vcc if bits[i-1] else 0}", f"{t1:.1f}u", f"{vcc if bits[i] else 0}"]
        pts += [f"{len(bits)*10}u", f"{vcc if bits[-1] else 0}"]
        return "PWL(" + " ".join(pts) + ")"

    a_bits   = [0, 1, 0, 1, 0, 1, 0, 1, 0, 0, 0]
    b_bits   = [0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0]
    c_bits   = [0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0]
    g1_bits  = [1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 1]
    g2a_bits = [0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0]
    g2b_bits = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]

    nl = (f"* 74hc138 decoder\n"
          f"Vcc vcc 0 {vcc}\n"
          f"Va a 0 {pwl(a_bits)}\n"
          f"Vb b 0 {pwl(b_bits)}\n"
          f"Vc c 0 {pwl(c_bits)}\n"
          f"Vg1 g1 0 {pwl(g1_bits)}\n"
          f"Vg2a g2a 0 {pwl(g2a_bits)}\n"
          f"Vg2b g2b 0 {pwl(g2b_bits)}\n"
          f"X1 a b c g1 g2a g2b y0 y1 y2 y3 y4 y5 y6 y7 vcc 0 74HC138\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 100n 110u\n.end\n")
    res = Simulator(nl, tmp_path / "hc138").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    ys = [np.real(vs.get(f"V(y{i})")) for i in range(8)]
    for step in range(11):
        ts = (step * 10 + 5) * 1e-6
        for idx in range(8):
            val = float(np.interp(ts, t, ys[idx]))
            want = 0.0 if (step < 8 and idx == step) else vcc
            assert abs(val - want) < 0.25, (step, idx, val, want)


def test_74hc595_shift_latch_mr_and_tristate(tmp_path):
    """74HC595 shifts 8-bit serial byte 0b10110010, latches on STCP, cascades Q7S, obeys _OE and _MR."""
    vcc = 5.0
    # Shift in MSB-first: 1, 0, 1, 1, 0, 0, 1, 0
    # After 8 SHCP rising edges: Q7=1, Q6=0, Q5=1, Q4=1, Q3=0, Q2=0, Q1=1, Q0=0 (i.e. byte 0xB2)
    bits = [1, 0, 1, 1, 0, 0, 1, 0]
    # SHCP pulses at 5, 15, 25, 35, 45, 55, 65, 75 us (period 10 us, width 4 us)
    # DS set 2 us before each rising edge
    ds_pts = ["0", f"{vcc if bits[0] else 0}"]
    for i in range(1, 8):
        tc = i * 10 + 1
        ds_pts += [f"{tc-0.1:.1f}u", f"{vcc if bits[i-1] else 0}", f"{tc:.1f}u", f"{vcc if bits[i] else 0}"]
    ds_pts += ["130u", f"{vcc if bits[-1] else 0}"]

    nl = (f"* 74hc595 shift register\n"
          f"Vcc vcc 0 {vcc}\n"
          f"Vds ds 0 PWL({' '.join(ds_pts)})\n"
          # 8 shift clock pulses (rising edges at 5, 15, ..., 75 us), then idle LOW
          f"Vshcp shcp 0 PWL(0 0 "
          + " ".join(f"{5+10*i-0.05:.2f}u 0 {5+10*i:.2f}u {vcc} {9+10*i:.2f}u {vcc} {9+10*i+0.05:.2f}u 0" for i in range(8))
          + " 130u 0)\n"
          # STCP latch pulse at 85 us (latches 0xB2) and again at 120 us (after _MR clears shift reg)
          f"Vstcp stcp 0 PWL(0 0 84.95u 0 85u {vcc} 88u {vcc} 88.05u 0 119.95u 0 120u {vcc} 123u {vcc} 123.05u 0 130u 0)\n"
          # _MR active-LOW pulse at 110..113 us (clears shift register, Q7S drops to 0)
          f"Vmr mr 0 PWL(0 {vcc} 109.95u {vcc} 110u 0 113u 0 113.05u {vcc} 130u {vcc})\n"
          # _OE goes HIGH (tri-state) at 95..105 us
          f"Voe oe 0 PWL(0 0 94.95u 0 95u {vcc} 104.95u {vcc} 105u 0 130u 0)\n"
          f"X1 ds shcp stcp mr oe q0 q1 q2 q3 q4 q5 q6 q7 q7s vcc 0 74HC595\n"
          # Weak pull-down on q7 to mid-rail (2.5 V) via 100k to prove Hi-Z when _OE=HIGH
          f"Vmid mid 0 2.5\n"
          f"Rpull q7 mid 100k\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 50n 130u 0 100n\n.end\n")
    res = Simulator(nl, tmp_path / "hc595").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    qs = [np.real(vs.get(f"V(q{i})")) for i in range(8)]
    q7s = np.real(vs.get("V(q7s)"))

    # Before STCP (t=82 us): Q7S already has bit 7 (=1), while latched Q7 is still 0
    assert float(np.interp(82e-6, t, q7s)) > 4.7
    assert float(np.interp(82e-6, t, qs[7])) < 0.3

    # After STCP (t=91 us): Q7..Q0 == [1, 0, 1, 1, 0, 0, 1, 0]
    expected_q = list(reversed(bits))  # Q0=0, Q1=1, Q2=0, Q3=0, Q4=1, Q5=1, Q6=0, Q7=1
    for i, want in enumerate(expected_q):
        val = float(np.interp(91e-6, t, qs[i]))
        assert abs(val - want * vcc) < 0.3, (i, val, want)

    # During _OE=HIGH (t=100 us): Q7 is Hi-Z so Rpull pulls it to ~2.5 V, while Q7S stays HIGH!
    assert abs(float(np.interp(100e-6, t, qs[7])) - 2.5) < 0.1
    assert float(np.interp(100e-6, t, q7s)) > 4.7

    # After _MR pulse (t=115 us): shift register cleared -> Q7S=0, but Q7 still latched=1 until STCP
    assert float(np.interp(115e-6, t, q7s)) < 0.3
    assert float(np.interp(115e-6, t, qs[7])) > 4.7

    # After second STCP (t=126 us): cleared shift register latched -> all Q0..Q7 == 0
    for i in range(8):
        assert float(np.interp(126e-6, t, qs[i])) < 0.3, i


@pytest.mark.parametrize("model", ["CD4051B", "CD4051"])
def test_cd4051_8ch_analog_mux(tmp_path, model):
    """CD4051B switches COM to X0..X7 with ~150 ohm Ron at 10 V and isolates when INH=HIGH."""
    vdd = 10.0
    # Distinct voltages on X0..X7: 1.0, 2.0, ..., 8.0 V
    def pwl(bits):
        pts = ["0", f"{vdd if bits[0] else 0}"]
        for i in range(1, len(bits)):
            pts += [f"{i*10-0.1:.1f}u", f"{vdd if bits[i-1] else 0}", f"{i*10:.1f}u", f"{vdd if bits[i] else 0}"]
        pts += [f"{len(bits)*10}u", f"{vdd if bits[-1] else 0}"]
        return "PWL(" + " ".join(pts) + ")"

    a_bits   = [0, 1, 0, 1, 0, 1, 0, 1, 0]
    b_bits   = [0, 0, 1, 1, 0, 0, 1, 1, 0]
    c_bits   = [0, 0, 0, 0, 1, 1, 1, 1, 0]
    inh_bits = [0, 0, 0, 0, 0, 0, 0, 0, 1]
    vx = "\n".join(f"Vx{i} x{i} 0 {i+1:.1f}" for i in range(8))

    nl = (f"* {model} mux\n"
          f"Vdd vdd 0 {vdd}\n"
          f"{vx}\n"
          f"Va a 0 {pwl(a_bits)}\n"
          f"Vb b 0 {pwl(b_bits)}\n"
          f"Vc c 0 {pwl(c_bits)}\n"
          f"Vinh inh 0 {pwl(inh_bits)}\n"
          f"X1 com x0 x1 x2 x3 x4 x5 x6 x7 a b c inh vdd 0 {model}\n"
          f"Rload com 0 10k\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 100n 90u\n.end\n")
    res = Simulator(nl, tmp_path / f"mux_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    t = np.real(p.x)
    com = np.real(VectorSet(p).get("V(com)"))
    for ch in range(8):
        val = float(np.interp((ch * 10 + 5) * 1e-6, t, com))
        # Ron ~ 150 ohm into 10k load -> ratio ~ 10000 / 10150 = 0.9852
        expected = (ch + 1.0) * (10000.0 / 10150.0)
        assert abs(val - expected) < 0.05, (ch, val, expected)
    # Inhibit at 85 us -> COM isolated (8 channels * 100 Meg off -> sum(1..8 V)/100M * 10k = 3.6 mV)
    assert abs(float(np.interp(85e-6, t, com))) < 5e-3


@pytest.mark.parametrize("model", ["CD4053B", "CD4053"])
def test_cd4053_2ch_analog_mux(tmp_path, model):
    """CD4053B selects X0 when SEL=0, X1 when SEL=1, and isolates when INH=1."""
    vdd = 10.0
    nl = (f"* {model} 2ch mux\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vx0 x0 0 2.5\n"
          f"Vx1 x1 0 7.5\n"
          f"Vsel sel 0 PWL(0 0 9.9u 0 10u {vdd} 30u {vdd})\n"
          f"Vinh inh 0 PWL(0 0 19.9u 0 20u {vdd} 30u {vdd})\n"
          f"X1 com x0 x1 sel inh vdd 0 {model}\n"
          f"Rload com 0 10k\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 100n 30u\n.end\n")
    res = Simulator(nl, tmp_path / f"mux2_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    t = np.real(p.x)
    com = np.real(VectorSet(p).get("V(com)"))
    assert abs(float(np.interp(5e-6, t, com)) - 2.5 * 10000 / 10150) < 0.05
    assert abs(float(np.interp(15e-6, t, com)) - 7.5 * 10000 / 10150) < 0.05
    assert abs(float(np.interp(25e-6, t, com))) < 2e-3


@pytest.mark.parametrize("model", ["CD4040B", "CD4040"])
def test_cd4040_12stage_ripple_counter(tmp_path, model):
    """CD4040B counts on falling CLK edges (Q1..Q5 checked across 18 clocks) and resets on RST=HIGH."""
    vdd = 5.0
    # PULSE(0 vdd 5u 50n 50n 5u 10u): rises at 5, 15, 25... us; FALLS at 10, 20, 30... us
    # Active-HIGH RST pulse at 183..186 us clears counter back to 0.
    nl = (f"* {model} binary ripple counter\n"
          f"Vdd vdd 0 {vdd}\n"
          f"Vclk clk 0 PULSE(0 {vdd} 5u 50n 50n 5u 10u)\n"
          f"Vrst rst 0 PWL(0 0 182.9u 0 183u {vdd} 186u {vdd} 186.1u 0 200u 0)\n"
          f"X1 clk rst q1 q2 q3 q4 q5 q6 q7 q8 q9 q10 q11 q12 vdd 0 {model}\n"
          f".lib tuxspice_logic_ext.lib\n"
          f".tran 100n 200u 0 200n\n.end\n")
    res = Simulator(nl, tmp_path / f"cnt_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    qs = [np.real(vs.get(f"V(q{i})")) for i in range(1, 13)]

    # Before first falling edge (t=7 us, while CLK is HIGH): count must still be 0 (not rising-edge!)
    for i in range(5):
        assert float(np.interp(7e-6, t, qs[i])) < 0.3, ("changed on rising edge!", i)

    # After k-th falling edge (at k*10 us), sample at (k*10 + 4) us -> binary count == k
    for k in range(1, 18):
        ts = (k * 10 + 4) * 1e-6
        for bit_idx in range(5):
            want = vdd if ((k >> bit_idx) & 1) else 0.0
            val = float(np.interp(ts, t, qs[bit_idx]))
            assert abs(val - want) < 0.35, (k, f"Q{bit_idx+1}", val, want)

    # During/after RST pulse (t=188 us, before next falling edge at 190 us): all Q1..Q12 == 0
    for i in range(12):
        assert float(np.interp(188e-6, t, qs[i])) < 0.3, (i, float(np.interp(188e-6, t, qs[i])))


def test_dac0808_binary_weighted_current(tmp_path):
    """DAC0808 sinks IOUT = Iref * code / 256 across 8-bit R-2R binary weights and scales with Iref."""
    codes = [0x00, 0x01, 0x02, 0x10, 0x55, 0x80, 0xAA, 0xFF]
    lines = ["Vcc vcc 0 5", "Vee vee 0 -15", "Vref vref 0 10"]
    for idx, code in enumerate(codes):
        # Reference resistor 5k from 10 V -> Iref = 2 mA; R15=5k from VREFM to GND
        rref = 5000.0 if idx < len(codes) - 1 else 2500.0  # test 4 mA Iref on 0xFF too!
        lines.append(f"Rref{idx} vref vp{idx} {rref}")
        lines.append(f"Rm{idx} vm{idx} 0 {rref}")
        bit_nodes = []
        for b in range(8):
            # A1 is MSB (bit 7), A8 is LSB (bit 0)
            bit_val = (code >> (7 - b)) & 1
            node = f"d{idx}_{b+1}"
            bit_nodes.append(node)
            lines.append(f"Vd{idx}_{b+1} {node} 0 {5.0 if bit_val else 0.0}")
        # Ammeter Vm_iout from GND to IOUT measures sinking current into IOUT pin
        lines.append(f"Vm{idx} 0 io{idx} 0")
        lines.append(f"X{idx} {' '.join(bit_nodes)} io{idx} vp{idx} vm{idx} vcc vee 0 DAC0808")

    nl = "* dac0808 codes\n" + "\n".join(lines) + "\n.lib tuxspice_logic_ext.lib\n.op\n.end\n"
    res = Simulator(nl, tmp_path / "dac0808").run()
    assert res.ok, res.errors
    vs = VectorSet(res.plots[0])
    for idx, code in enumerate(codes):
        rref = 5000.0 if idx < len(codes) - 1 else 2500.0
        iref = 10.0 / rref
        want = iref * (code / 256.0)
        got = float(np.real(vs.get(f"I(Vm{idx})"))[0])
        assert abs(got - want) < max(2e-6, 0.005 * want), (hex(code), got, want)


def test_co_inclusion_and_schematic_netlist(tmp_path):
    """tuxspice_logic_ext.lib co-includes cleanly with tuxspice_74xx.lib and tuxspice_cd4000.lib."""
    from pyltspice.model import asc
    from pyltspice.model.library import default_library
    from pyltspice.model.netlist import generate_netlist

    sch = asc.parse_asc(
        "Version 4\nSHEET 1 880 680\n"
        "SYMBOL 74xx\\\\74HC08 0 0 R0\nSYMATTR InstName U1\n"
        "FLAG -48 -16 a\nFLAG -48 16 b\nFLAG 48 0 y\nFLAG 0 -48 vcc\nFLAG 0 48 0\n"
        "TEXT 0 200 Left 2 !Vcc vcc 0 5\\nVa a 0 5\\nVb b 0 5\n"
        "TEXT 0 240 Left 2 !.lib tuxspice_74xx.lib\\n.lib tuxspice_cd4000.lib\\n.op\n"
    )
    nl = generate_netlist(sch, default_library()).text
    assert "XU1 a b y vcc 0 74HC08" in nl and "tuxspice_logic_ext.lib" in nl
    res = Simulator(nl, tmp_path / "co_incl").run()
    assert res.ok, res.errors
    assert float(np.real(VectorSet(res.plots[0]).get("V(y)"))[0]) > 4.9
