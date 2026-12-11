"""Verification tests for TuxSpice Robotistan 74HC/74LS/CD4000/Shift-Register logic ICs."""
import re
import numpy as np
import pytest

from pyltspice import config
from pyltspice.model.asy import load_asy
from pyltspice.sim.runner import Simulator
from pyltspice.sim.vectors import VectorSet

from .conftest import needs_ngspice

pytestmark = needs_ngspice


ROBOTISTAN_LOGIC_SYMBOLS = {
    ("74xx", "74LS06"): ["A", "Y", "VCC", "GND"],
    ("74xx", "74LS11"): ["A", "B", "C", "Y", "VCC", "GND"],
    ("74xx", "74LS86"): ["A", "B", "Y", "VCC", "GND"],
    ("74xx", "74HC20"): ["A", "B", "C", "D", "Y", "VCC", "GND"],
    ("74xx", "74HC367"): ["A", "OE_B", "Y", "VCC", "GND"],
    ("74xx", "74HC153"): ["I0", "I1", "I2", "I3", "S0", "S1", "OE_B", "Y", "VCC", "GND"],
    ("74xx", "74HC283"): ["A0", "A1", "A2", "A3", "B0", "B1", "B2", "B3", "C0",
                          "S0", "S1", "S2", "S3", "C4", "VCC", "GND"],
    ("74xx", "74LS76"): ["J", "K", "CLK", "PRE_B", "CLR_B", "Q", "Q_B", "VCC", "GND"],
    ("74xx", "74HC76"): ["J", "K", "CLK", "PRE_B", "CLR_B", "Q", "Q_B", "VCC", "GND"],
    ("74xx", "74HC193"): ["CPU", "CPD", "PL_B", "MR", "D0", "D1", "D2", "D3",
                          "Q0", "Q1", "Q2", "Q3", "TCU_B", "TCD_B", "VCC", "GND"],
    ("74xx", "74HC393"): ["CP_B", "MR", "Q0", "Q1", "Q2", "Q3", "VCC", "GND"],
    ("74xx", "74LS90"): ["CKA", "CKB", "R01", "R02", "R91", "R92",
                         "QA", "QB", "QC", "QD", "VCC", "GND"],
    ("74xx", "74LS47"): ["A", "B", "C", "D", "LT_B", "RBI_B", "BI_B",
                         "SA", "SB", "SC", "SD", "SE", "SF", "SG", "VCC", "GND"],
    ("74xx", "NPIC6C595"): ["SER", "SRCLK", "RCLK", "OE_B", "SRCLR_B",
                            "Q0", "Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7",
                            "QH_P", "VCC", "GND"],
    ("CD4000", "CD4027B"): ["J", "K", "CLK", "SET", "RST", "Q", "Q_B", "VDD", "VSS"],
    ("CD4000", "CD4015B"): ["D", "CLK", "RST", "Q0", "Q1", "Q2", "Q3", "VDD", "VSS"],
    ("CD4000", "CD4511B"): ["A", "B", "C", "D", "LT_B", "BL_B", "LE",
                            "SA", "SB", "SC", "SD", "SE", "SF", "SG", "VDD", "VSS"],
}


def _pwl_bits(bits, step_us, vhi, tr_us=0.05):
    """Build a PWL(...) string holding bits[k] during [k*step_us, (k+1)*step_us]."""
    pts = []
    for k, b in enumerate(bits):
        v = vhi if b else 0.0
        t0 = k * step_us
        t1 = (k + 1) * step_us - tr_us
        if k == 0:
            pts.append(f"0 {v}")
        else:
            pts.append(f"{t0:.4g}u {v}")
        pts.append(f"{t1:.4g}u {v}")
    pts.append(f"{len(bits) * step_us:.4g}u {vhi if bits[-1] else 0.0}")
    return "PWL(" + " ".join(pts) + ")"


def _sample(vs, t, node, ts):
    return float(np.interp(ts, t, np.real(vs.get(f"V({node})"))))


@pytest.mark.parametrize(
    "folder,name,pins",
    [(f, n, p) for (f, n), p in sorted(ROBOTISTAN_LOGIC_SYMBOLS.items())],
)
def test_symbols_match_subckt_and_grid(folder, name, pins):
    sym = load_asy(config.BUNDLED_SYM / folder / f"{name}.asy")
    assert sym.attrs["SpiceModel"] == name
    assert sym.attrs["Value"] == name
    assert sym.attrs["Prefix"] == "X"
    assert sym.attrs["ModelFile"] == "tuxspice_robotistan_logic.lib"
    assert len(sym.attrs.get("Description", "")) > 15
    ordered = sorted(sym.pins, key=lambda p: int(p.attrs.get("SpiceOrder", 0)))
    assert [p.name for p in ordered] == pins
    for p in ordered:
        assert p.x % 16 == 0 and p.y % 16 == 0, (name, p.name, p.x, p.y)

    # Verify 1-to-1 pin count against the .subckt header in tuxspice_robotistan_logic.lib
    lib_text = (config.BUNDLED_MODELS / "tuxspice_robotistan_logic.lib").read_text()
    m = re.search(rf"^\.subckt\s+{re.escape(name)}\s+(.+)$", lib_text, re.MULTILINE | re.IGNORECASE)
    assert m is not None, f"Missing .subckt {name}"
    subckt_pins = m.group(1).split()
    assert len(subckt_pins) == len(pins), (name, subckt_pins, pins)


def test_74ls06_open_collector_hv_inverter(tmp_path):
    """74LS06 open-collector inverter pulls up to 12 V when A=0 and sinks LOW when A=1."""
    nl = (
        "* 74LS06 open-collector HV test\n"
        "Vcc vcc 0 5\n"
        "Vhv hv 0 12\n"
        "Va a 0 PWL(0 0 9.9u 0 10u 5 20u 5)\n"
        "Rpu hv y 1k\n"
        "X1 a y vcc 0 74LS06\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 20u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "ls06").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    # A=0 -> open collector OFF -> Y pulled to 12 V
    assert abs(_sample(vs, t, "y", 5e-6) - 12.0) < 0.1
    # A=1 -> open collector ON -> Y pulled LOW (~12mA * 15ohm ~ 0.18 V)
    assert _sample(vs, t, "y", 15e-6) < 0.35


def test_74ls11_and_74ls86_truth_tables(tmp_path):
    """74LS11 (3-input AND) and 74LS86 (2-input XOR) TTL truth tables."""
    a_bits = [0, 1, 0, 1, 0, 1, 0, 1]
    b_bits = [0, 0, 1, 1, 0, 0, 1, 1]
    c_bits = [0, 0, 0, 0, 1, 1, 1, 1]
    nl = (
        "* 74LS11 & 74LS86 truth tables\n"
        "Vcc vcc 0 5\n"
        f"Va a 0 {_pwl_bits(a_bits, 10, 5.0)}\n"
        f"Vb b 0 {_pwl_bits(b_bits, 10, 5.0)}\n"
        f"Vc c 0 {_pwl_bits(c_bits, 10, 5.0)}\n"
        "X11 a b c y11 vcc 0 74LS11\n"
        "X86 a b y86 vcc 0 74LS86\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 80u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "ls11_ls86").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    for k in range(8):
        ts = (k * 10 + 5) * 1e-6
        a, b, c = a_bits[k], b_bits[k], c_bits[k]
        y11 = _sample(vs, t, "y11", ts)
        y86 = _sample(vs, t, "y86", ts)
        if a and b and c:
            assert 3.0 < y11 < 3.8, (k, y11)
        else:
            assert y11 < 0.4, (k, y11)
        if a ^ b:
            assert 3.0 < y86 < 3.8, (k, y86)
        else:
            assert y86 < 0.4, (k, y86)


@pytest.mark.parametrize("vcc", [3.3, 5.0])
def test_74hc20_4input_nand_truth_table(tmp_path, vcc):
    """74HC20 4-input NAND gate truth table across all 16 combinations."""
    a_bits = [(k >> 0) & 1 for k in range(16)]
    b_bits = [(k >> 1) & 1 for k in range(16)]
    c_bits = [(k >> 2) & 1 for k in range(16)]
    d_bits = [(k >> 3) & 1 for k in range(16)]
    nl = (
        f"* 74HC20 truth table {vcc}V\n"
        f"Vcc vcc 0 {vcc}\n"
        f"Va a 0 {_pwl_bits(a_bits, 5, vcc)}\n"
        f"Vb b 0 {_pwl_bits(b_bits, 5, vcc)}\n"
        f"Vc c 0 {_pwl_bits(c_bits, 5, vcc)}\n"
        f"Vd d 0 {_pwl_bits(d_bits, 5, vcc)}\n"
        "X1 a b c d y vcc 0 74HC20\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 80u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / f"hc20_{int(vcc*10)}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    for k in range(16):
        ts = (k * 5 + 2.5) * 1e-6
        want = 0.0 if k == 15 else vcc
        val = _sample(vs, t, "y", ts)
        assert abs(val - want) < 0.05 * vcc, (k, val, want)


def test_74hc367_tristate_buffer(tmp_path):
    """74HC367 passes A when OE_B=0 and goes Hi-Z (midpoint divider 2.5 V) when OE_B=1."""
    nl = (
        "* 74HC367 3-state buffer\n"
        "Vcc vcc 0 5\n"
        "Va a 0 PWL(0 0 9.9u 0 10u 5 19.9u 5 20u 0 29.9u 0 30u 5 40u 5)\n"
        "Voe oe 0 PWL(0 0 19.9u 0 20u 5 40u 5)\n"
        "Rpu vcc y 10k\n"
        "Rpd y 0 10k\n"
        "X1 a oe y vcc 0 74HC367\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 40u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "hc367").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    # OE_B=0: active drive overrides 10k/10k divider
    assert _sample(vs, t, "y", 5e-6) < 0.1
    assert _sample(vs, t, "y", 15e-6) > 4.9
    # OE_B=1: Hi-Z, divider settles at 2.5 V regardless of A
    assert abs(_sample(vs, t, "y", 25e-6) - 2.5) < 0.05
    assert abs(_sample(vs, t, "y", 35e-6) - 2.5) < 0.05


def test_74hc153_4to1_mux(tmp_path):
    """74HC153 selects I0..I3 via (S1, S0) and forces Y=0 when OE_B=1."""
    # Set I0=1, I1=0, I2=1, I3=0; cycle (S1,S0)=00,01,10,11 with OE_B=0, then OE_B=1 with S=00
    s0_bits = [0, 1, 0, 1, 0]
    s1_bits = [0, 0, 1, 1, 0]
    oe_bits = [0, 0, 0, 0, 1]
    nl = (
        "* 74HC153 4-to-1 mux\n"
        "Vcc vcc 0 5\n"
        "Vi0 i0 0 5\n"
        "Vi1 i1 0 0\n"
        "Vi2 i2 0 5\n"
        "Vi3 i3 0 0\n"
        f"Vs0 s0 0 {_pwl_bits(s0_bits, 10, 5.0)}\n"
        f"Vs1 s1 0 {_pwl_bits(s1_bits, 10, 5.0)}\n"
        f"Voe oe 0 {_pwl_bits(oe_bits, 10, 5.0)}\n"
        "X1 i0 i1 i2 i3 s0 s1 oe y vcc 0 74HC153\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 50u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "hc153").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    for k, want in enumerate([5.0, 0.0, 5.0, 0.0, 0.0]):
        val = _sample(vs, t, "y", (k * 10 + 5) * 1e-6)
        assert abs(val - want) < 0.1, (k, val, want)


def test_74hc283_4bit_full_adder(tmp_path):
    """74HC283 4-bit binary full adder verifies sum and carry-out across test vectors."""
    vectors = [
        (0, 0, 0),
        (5, 3, 0),
        (9, 6, 0),
        (9, 6, 1),
        (12, 7, 0),
        (15, 15, 1),
    ]
    a_bits = [[(a >> i) & 1 for a, _, _ in vectors] for i in range(4)]
    b_bits = [[(b >> i) & 1 for _, b, _ in vectors] for i in range(4)]
    c0_bits = [c for _, _, c in vectors]
    lines = ["* 74HC283 4-bit adder", "Vcc vcc 0 5"]
    for i in range(4):
        lines.append(f"Va{i} a{i} 0 {_pwl_bits(a_bits[i], 10, 5.0)}")
        lines.append(f"Vb{i} b{i} 0 {_pwl_bits(b_bits[i], 10, 5.0)}")
    lines.append(f"Vc0 c0 0 {_pwl_bits(c0_bits, 10, 5.0)}")
    lines.append("X1 a0 a1 a2 a3 b0 b1 b2 b3 c0 s0 s1 s2 s3 c4 vcc 0 74HC283")
    lines.append(".lib tuxspice_robotistan_logic.lib")
    lines.append(f".tran 50n {len(vectors)*10}u 0 100n")
    lines.append(".end\n")
    res = Simulator("\n".join(lines), tmp_path / "hc283").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    for k, (a, b, c0) in enumerate(vectors):
        ts = (k * 10 + 5) * 1e-6
        total = a + b + c0
        got = 0
        for i, node in enumerate(["s0", "s1", "s2", "s3", "c4"]):
            v = _sample(vs, t, node, ts)
            assert v < 0.2 or v > 4.8, (k, node, v)
            if v > 2.5:
                got |= (1 << i)
        assert got == total, (a, b, c0, got, total)


@pytest.mark.parametrize("model,vhi_min", [("74LS76", 3.0), ("74HC76", 4.7)])
def test_74xx76_jk_flip_flop_falling_edge(tmp_path, model, vhi_min):
    """74LS76 and 74HC76 falling-edge JK FF: Set, Hold, Toggle, Reset, async PRE_B/CLR_B."""
    # CLK pulses high at 2-5u, 12-15u, 22-25u, 32-35u, 42-45u (falling edges at 5,15,25,35,45 us)
    # 0..10u: J=1, K=0 -> Set Q=1 on falling edge at 5u
    # 10..20u: J=0, K=0 -> Hold Q=1 on falling edge at 15u
    # 20..30u: J=1, K=1 -> Toggle Q=0 on falling edge at 25u
    # 30..40u: J=1, K=1 -> Toggle Q=1 on falling edge at 35u
    # 40..50u: J=0, K=1 -> Reset Q=0 on falling edge at 45u
    # 52..55u: PRE_B=0 -> async Q=1
    # 62..65u: CLR_B=0 -> async Q=0
    nl = (
        f"* {model} JK FF test\n"
        "Vcc vcc 0 5\n"
        "Vclk clk 0 PULSE(0 5 2u 50n 50n 3u 10u)\n"
        f"Vj j 0 {_pwl_bits([1, 0, 1, 1, 0, 0, 0], 10, 5.0)}\n"
        f"Vk k 0 {_pwl_bits([0, 0, 1, 1, 1, 0, 0], 10, 5.0)}\n"
        "Vpre pre 0 PWL(0 5 51.9u 5 52u 0 55u 0 55.1u 5 70u 5)\n"
        "Vclr clr 0 PWL(0 5 61.9u 5 62u 0 65u 0 65.1u 5 70u 5)\n"
        f"X1 j k clk pre clr q q_b vcc 0 {model}\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 70u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / f"jk_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    # Check before first falling edge (still 0 even though CLK rose at 2u!)
    assert _sample(vs, t, "q", 4e-6) < 0.4
    checks = [
        (8e-6, 1),   # Set
        (18e-6, 1),  # Hold
        (28e-6, 0),  # Toggle -> 0
        (38e-6, 1),  # Toggle -> 1
        (48e-6, 0),  # Reset -> 0
        (54e-6, 1),  # Async PRE_B
        (64e-6, 0),  # Async CLR_B
    ]
    for ts, want in checks:
        vq = _sample(vs, t, "q", ts)
        vqb = _sample(vs, t, "q_b", ts)
        if want:
            assert vq > vhi_min and vqb < 0.4, (model, ts, vq, vqb)
        else:
            assert vq < 0.4 and vqb > vhi_min, (model, ts, vq, vqb)


@pytest.mark.parametrize("model", ["CD4027B", "CD4027"])
def test_cd4027b_jk_flip_flop_rising_edge(tmp_path, model):
    """CD4027B rising-edge JK FF at 10 V VDD: Set, Hold, Toggle, Reset, async SET/RST."""
    vdd = 10.0
    # Rising edges at 5, 15, 25, 35, 45 us
    nl = (
        f"* {model} JK FF test\n"
        f"Vdd vdd 0 {vdd}\n"
        f"Vclk clk 0 PULSE(0 {vdd} 5u 50n 50n 3u 10u)\n"
        f"Vj j 0 {_pwl_bits([1, 0, 1, 1, 0, 0, 0], 10, vdd)}\n"
        f"Vk k 0 {_pwl_bits([0, 0, 1, 1, 1, 0, 0], 10, vdd)}\n"
        f"Vset set 0 PWL(0 0 51.9u 0 52u {vdd} 55u {vdd} 55.1u 0 70u 0)\n"
        f"Vrst rst 0 PWL(0 0 61.9u 0 62u {vdd} 65u {vdd} 65.1u 0 70u 0)\n"
        f"X1 j k clk set rst q q_b vdd 0 {model}\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 70u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / f"jk_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    assert _sample(vs, t, "q", 3e-6) < 0.5
    for ts, want in [(7e-6, 1), (17e-6, 1), (27e-6, 0), (37e-6, 1), (47e-6, 0), (54e-6, 1), (64e-6, 0)]:
        vq = _sample(vs, t, "q", ts)
        vqb = _sample(vs, t, "q_b", ts)
        if want:
            assert vq > 9.5 and vqb < 0.5, (model, ts, vq, vqb)
        else:
            assert vq < 0.5 and vqb > 9.5, (model, ts, vq, vqb)


def test_74hc193_up_down_counter(tmp_path):
    """74HC193 verifies MR clear, PL_B parallel load (13), count up to 15->0 (TCU_B), count down to 15->14 (TCD_B)."""
    # Timeline:
    # 0..5u: MR=1 -> Q=0
    # 5..10u: MR=0, PL_B=0, D=13 (1101) -> Q=13
    # 10..40u: PL_B=1, CPD=5V, CPU pulses LOW then rises at 15u (Q=14), 25u (Q=15), 35u (Q=0)
    #   At 32u: Q=15 and CPU=0 -> TCU_B=0!
    # 40..65u: CPU=5V, CPD pulses LOW then rises at 45u (Q=15), 55u (Q=14)
    #   At 42u: Q=0 and CPD=0 -> TCD_B=0!
    nl = (
        "* 74HC193 up/down counter test\n"
        "Vcc vcc 0 5\n"
        "Vmr mr 0 PWL(0 5 4.9u 5 5u 0 65u 0)\n"
        "Vpl pl 0 PWL(0 5 5.9u 5 6u 0 9u 0 9.1u 5 65u 5)\n"
        "Vd0 d0 0 5\n"
        "Vd1 d1 0 0\n"
        "Vd2 d2 0 5\n"
        "Vd3 d3 0 5\n"
        "Vcpu cpu 0 PWL(0 5 11.9u 5 12u 0 14.9u 0 15u 5 21.9u 5 22u 0 24.9u 0 25u 5 31.9u 5 32u 0 34.9u 0 35u 5 65u 5)\n"
        "Vcpd cpd 0 PWL(0 5 41.9u 5 42u 0 44.9u 0 45u 5 51.9u 5 52u 0 54.9u 0 55u 5 65u 5)\n"
        "X1 cpu cpd pl mr d0 d1 d2 d3 q0 q1 q2 q3 tcu_b tcd_b vcc 0 74HC193\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 65u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "hc193").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)

    def read_q(ts):
        val = 0
        for i in range(4):
            if _sample(vs, t, f"q{i}", ts) > 2.5:
                val |= (1 << i)
        return val

    assert read_q(3e-6) == 0    # MR clear
    assert read_q(8e-6) == 13   # Parallel load 13
    assert read_q(18e-6) == 14  # Count up -> 14
    assert read_q(28e-6) == 15  # Count up -> 15
    assert _sample(vs, t, "tcu_b", 28e-6) > 4.5  # CPU=HIGH -> TCU_B=HIGH
    assert _sample(vs, t, "tcu_b", 33.5e-6) < 0.3  # Q=15 & CPU=LOW -> TCU_B=LOW
    assert read_q(38e-6) == 0   # Wrap 15 -> 0
    assert _sample(vs, t, "tcd_b", 38e-6) > 4.5  # CPD=HIGH -> TCD_B=HIGH
    assert _sample(vs, t, "tcd_b", 43.5e-6) < 0.3  # Q=0 & CPD=LOW -> TCD_B=LOW
    assert read_q(48e-6) == 15  # Count down 0 -> 15
    assert read_q(58e-6) == 14  # Count down 15 -> 14


def test_74hc393_4bit_ripple_counter(tmp_path):
    """74HC393 counts 0..15->0 on falling CP_B edges and resets on active-HIGH MR."""
    # Falling edges at 6, 16, 26, ..., 166 us (17 falling edges), MR pulse at 172..176 us
    nl = (
        "* 74HC393 ripple counter\n"
        "Vcc vcc 0 5\n"
        "Vcp cp 0 PULSE(0 5 1u 50n 50n 5u 10u)\n"
        "Vmr mr 0 PWL(0 0 171.9u 0 172u 5 176u 5 176.1u 0 180u 0)\n"
        "X1 cp mr q0 q1 q2 q3 vcc 0 74HC393\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 180u 0 200n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "hc393").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)

    def read_q(ts):
        val = 0
        for i in range(4):
            if _sample(vs, t, f"q{i}", ts) > 2.5:
                val |= (1 << i)
        return val

    for k in range(17):
        ts = (k * 10 + 9) * 1e-6
        assert read_q(ts) == (k + 1) % 16, (k, read_q(ts))
    assert read_q(174e-6) == 0


def test_74ls90_decade_counter(tmp_path):
    """74LS90 BCD decade counter (QA->CKB): counts 0..9->0, R01&R02->0, R91&R92->9."""
    # Falling edges of CKA at 6, 16, ..., 106 us (11 falling edges -> 1..9, 0, 1)
    # 112..116u: R91=R92=5V -> set to 9 (1001)
    # 122..126u: R01=R02=5V -> reset to 0 (0000)
    nl = (
        "* 74LS90 decade counter\n"
        "Vcc vcc 0 5\n"
        "Vcka cka 0 PULSE(0 5 1u 50n 50n 5u 10u)\n"
        "Vr01 r01 0 PWL(0 0 121.9u 0 122u 5 126u 5 126.1u 0 130u 0)\n"
        "Vr02 r02 0 PWL(0 0 121.9u 0 122u 5 126u 5 126.1u 0 130u 0)\n"
        "Vr91 r91 0 PWL(0 0 111.9u 0 112u 5 116u 5 116.1u 0 130u 0)\n"
        "Vr92 r92 0 PWL(0 0 111.9u 0 112u 5 116u 5 116.1u 0 130u 0)\n"
        "X1 cka qa r01 r02 r91 r92 qa qb qc qd vcc 0 74LS90\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 130u 0 200n\n.end\n"
    )
    res = Simulator(nl, tmp_path / "ls90").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)

    def read_bcd(ts):
        val = 0
        for i, node in enumerate(["qa", "qb", "qc", "qd"]):
            if _sample(vs, t, node, ts) > 1.8:
                val |= (1 << i)
        return val

    for k in range(11):
        ts = (k * 10 + 9) * 1e-6
        assert read_bcd(ts) == (k + 1) % 10, (k, read_bcd(ts))
    assert read_bcd(114e-6) == 9
    assert read_bcd(124e-6) == 0


# Standard 7-segment patterns (SA..SG, 1 = ON) for digits 0..9 on 74LS47 and CD4511B
SEG_TABLE = {
    0: (1, 1, 1, 1, 1, 1, 0),
    1: (0, 1, 1, 0, 0, 0, 0),
    2: (1, 1, 0, 1, 1, 0, 1),
    3: (1, 1, 1, 1, 0, 0, 1),
    4: (0, 1, 1, 0, 0, 1, 1),
    5: (1, 0, 1, 1, 0, 1, 1),
    6: (0, 0, 1, 1, 1, 1, 1),
    7: (1, 1, 1, 0, 0, 0, 0),
    8: (1, 1, 1, 1, 1, 1, 1),
    9: (1, 1, 1, 0, 0, 1, 1),
}


def test_74ls47_bcd_to_7seg_open_collector(tmp_path):
    """74LS47 decodes 0..9 with active-LOW open-collector pull-ups, RBI_B, LT_B, and BI_B."""
    # Steps 0..9: digits 0..9 with LT_B=1, RBI_B=1, BI_B=1
    # Step 10: digit 0 with RBI_B=0 -> all OFF (leading zero blank)
    # Step 11: digit 1 with LT_B=0 -> all ON (lamp test)
    # Step 12: digit 8 with BI_B=0 -> all OFF (blanking)
    digits = list(range(10)) + [0, 1, 8]
    lt_bits = [1] * 10 + [1, 0, 1]
    rbi_bits = [1] * 10 + [0, 1, 1]
    bi_bits = [1] * 10 + [1, 1, 0]
    a_bits = [(d >> 0) & 1 for d in digits]
    b_bits = [(d >> 1) & 1 for d in digits]
    c_bits = [(d >> 2) & 1 for d in digits]
    d_bits = [(d >> 3) & 1 for d in digits]
    lines = [
        "* 74LS47 BCD to 7-seg test",
        "Vcc vcc 0 5",
        "Vpu vpu 0 10",
        f"Va a 0 {_pwl_bits(a_bits, 5, 5.0)}",
        f"Vb b 0 {_pwl_bits(b_bits, 5, 5.0)}",
        f"Vc c 0 {_pwl_bits(c_bits, 5, 5.0)}",
        f"Vd d 0 {_pwl_bits(d_bits, 5, 5.0)}",
        f"Vlt lt 0 {_pwl_bits(lt_bits, 5, 5.0)}",
        f"Vrbi rbi 0 {_pwl_bits(rbi_bits, 5, 5.0)}",
        f"Vbi bi 0 {_pwl_bits(bi_bits, 5, 5.0)}",
        "X1 a b c d lt rbi bi sa sb sc sd se sf sg vcc 0 74LS47",
    ]
    for s in ["sa", "sb", "sc", "sd", "se", "sf", "sg"]:
        lines.append(f"R{s} vpu {s} 1k")
    lines.append(".lib tuxspice_robotistan_logic.lib")
    lines.append(f".tran 50n {len(digits)*5}u 0 100n")
    lines.append(".end\n")
    res = Simulator("\n".join(lines), tmp_path / "ls47").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    expected = [SEG_TABLE[d] for d in range(10)] + [(0,)*7, (1,)*7, (0,)*7]
    segs = ["sa", "sb", "sc", "sd", "se", "sf", "sg"]
    for k, want_pat in enumerate(expected):
        ts = (k * 5 + 2.5) * 1e-6
        for s, on in zip(segs, want_pat):
            v = _sample(vs, t, s, ts)
            if on:
                assert v < 0.35, (k, s, v)
            else:
                assert abs(v - 10.0) < 0.1, (k, s, v)


@pytest.mark.parametrize("model", ["CD4511B", "CD4511"])
def test_cd4511b_bcd_to_7seg_latch_decoder(tmp_path, model):
    """CD4511B active-HIGH decoder at 10 V VDD: 0..9, blank on 10, LE latch hold, LT_B, BL_B."""
    vdd = 10.0
    # Steps 0..9: digits 0..9 (LE=0, LT_B=1, BL_B=1)
    # Step 10: digit 10 (invalid BCD) -> all OFF
    # Step 11: digit 5 with LE=0 -> displays 5
    # Step 12: input changes to 2 with LE=1 -> still holds 5!
    # Step 13: LT_B=0 -> all ON
    # Step 14: BL_B=0 (LT_B=1) -> all OFF
    digits = list(range(10)) + [10, 5, 2, 0, 8]
    le_bits = [0] * 12 + [1, 0, 0]
    lt_bits = [1] * 13 + [0, 1]
    bl_bits = [1] * 14 + [0]
    a_bits = [(d >> 0) & 1 for d in digits]
    b_bits = [(d >> 1) & 1 for d in digits]
    c_bits = [(d >> 2) & 1 for d in digits]
    d_bits = [(d >> 3) & 1 for d in digits]
    nl = (
        f"* {model} BCD to 7-seg test\n"
        f"Vdd vdd 0 {vdd}\n"
        f"Va a 0 {_pwl_bits(a_bits, 5, vdd)}\n"
        f"Vb b 0 {_pwl_bits(b_bits, 5, vdd)}\n"
        f"Vc c 0 {_pwl_bits(c_bits, 5, vdd)}\n"
        f"Vd d 0 {_pwl_bits(d_bits, 5, vdd)}\n"
        f"Vlt lt 0 {_pwl_bits(lt_bits, 5, vdd)}\n"
        f"Vbl bl 0 {_pwl_bits(bl_bits, 5, vdd)}\n"
        f"Vle le 0 {_pwl_bits(le_bits, 5, vdd)}\n"
        f"X1 a b c d lt bl le sa sb sc sd se sf sg vdd 0 {model}\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        f".tran 50n {len(digits)*5}u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / f"cd4511_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    expected = [SEG_TABLE[d] for d in range(10)] + [(0,)*7, SEG_TABLE[5], SEG_TABLE[5], (1,)*7, (0,)*7]
    segs = ["sa", "sb", "sc", "sd", "se", "sf", "sg"]
    for k, want_pat in enumerate(expected):
        ts = (k * 5 + 2.5) * 1e-6
        for s, on in zip(segs, want_pat):
            v = _sample(vs, t, s, ts)
            if on:
                assert v > 9.5, (model, k, s, v)
            else:
                assert v < 0.5, (model, k, s, v)


@pytest.mark.parametrize("model", ["CD4015B", "CD4015"])
def test_cd4015b_4stage_shift_register(tmp_path, model):
    """CD4015B shifts 4-bit pattern [1, 0, 1, 1] through Q0..Q3 on rising CLK and resets on RST."""
    vdd = 10.0
    # Rising CLK edges at 5, 15, 25, 35 us; D holds [1, 0, 1, 1] during each clock period
    # After 4 clocks (at 38 us): Q0=1 (newest), Q1=1, Q2=0, Q3=1 (oldest)
    # RST pulse at 42..46 us clears Q0..Q3=0
    nl = (
        f"* {model} shift register test\n"
        f"Vdd vdd 0 {vdd}\n"
        f"Vclk clk 0 PULSE(0 {vdd} 5u 50n 50n 3u 10u)\n"
        f"Vd d 0 {_pwl_bits([1, 0, 1, 1, 0], 10, vdd)}\n"
        f"Vrst rst 0 PWL(0 0 41.9u 0 42u {vdd} 46u {vdd} 46.1u 0 50u 0)\n"
        f"X1 d clk rst q0 q1 q2 q3 vdd 0 {model}\n"
        ".lib tuxspice_robotistan_logic.lib\n"
        ".tran 50n 50u 0 100n\n.end\n"
    )
    res = Simulator(nl, tmp_path / f"cd4015_{model}").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)
    # Check progressive shifting after each rising edge
    stages = [
        (8e-6,  [1, 0, 0, 0]),
        (18e-6, [0, 1, 0, 0]),
        (28e-6, [1, 0, 1, 0]),
        (38e-6, [1, 1, 0, 1]),
        (44e-6, [0, 0, 0, 0]),  # RST
    ]
    for ts, want in stages:
        for i, bit in enumerate(want):
            v = _sample(vs, t, f"q{i}", ts)
            if bit:
                assert v > 9.5, (model, ts, i, v)
            else:
                assert v < 0.5, (model, ts, i, v)


def test_npic6c595_power_shift_register(tmp_path):
    """NPIC6C595 shifts 0xA5, latches to 24 V open-drain DMOS outputs, checks QH_P, OE_B, SRCLR_B."""
    # Shift in 8 bits MSB-first so Q7=bit7..Q0=bit0 = 0xA5 = 0b10100101:
    # Clocks 0..7 shift in: [1, 0, 1, 0, 0, 1, 0, 1] -> after 8 clocks:
    #   s7=1, s6=0, s5=1, s4=0, s3=0, s2=1, s1=0, s0=1 (0xA5!)
    #   QH_P = s7 = 1 (5 V push-pull)
    # RCLK rises at 85 us -> latches 0xA5 into Q0..Q7 (1-bits pull 24 V pull-up LOW, 0-bits stay 24 V)
    # OE_B goes HIGH at 92..98 us -> all Q0..Q7 go OFF (24 V)
    # SRCLR_B goes LOW at 102..106 us -> clears shift register so QH_P -> 0 V
    bits = [1, 0, 1, 0, 0, 1, 0, 1]
    # 8 SRCLK pulses at 5, 15, ..., 75 us (stay 0 after 80 us)
    srclk_pts = ["0 0"]
    for k in range(8):
        t_r = k * 10 + 5
        t_f = k * 10 + 8
        srclk_pts.extend([f"{t_r-0.05}u 0", f"{t_r}u 5", f"{t_f}u 5", f"{t_f+0.05}u 0"])
    srclk_pts.append("110u 0")
    lines = [
        "* NPIC6C595 power shift register test",
        "Vcc vcc 0 5",
        "Vhv hv 0 24",
        f"Vser ser 0 {_pwl_bits(bits + [0, 0, 0], 10, 5.0)}",
        "Vsrclk srclk 0 PWL(" + " ".join(srclk_pts) + ")",
        "Vrclk rclk 0 PWL(0 0 84.9u 0 85u 5 88u 5 88.1u 0 110u 0)",
        "Voe oe 0 PWL(0 0 91.9u 0 92u 5 98u 5 98.1u 0 110u 0)",
        "Vclr clr 0 PWL(0 5 101.9u 5 102u 0 106u 0 106.1u 5 110u 5)",
        "X1 ser srclk rclk oe clr q0 q1 q2 q3 q4 q5 q6 q7 qh_p vcc 0 NPIC6C595",
    ]
    for i in range(8):
        lines.append(f"Rpu{i} hv q{i} 1k")
    lines.append(".lib tuxspice_robotistan_logic.lib")
    lines.append(".tran 50n 110u 0 150n")
    lines.append(".end\n")
    res = Simulator("\n".join(lines), tmp_path / "npic6c595").run()
    assert res.ok, res.errors
    p = res.main_plot()
    vs = VectorSet(p)
    t = np.real(p.x)

    # After 8 shift clocks (82 us), QH_P = s7 = 1 (5 V)
    assert _sample(vs, t, "qh_p", 82e-6) > 4.7
    # Before RCLK (82 us), storage register is 0 -> all open-drain outputs OFF (24 V)
    for i in range(8):
        assert abs(_sample(vs, t, f"q{i}", 82e-6) - 24.0) < 0.2
    # After RCLK (89 us), 0xA5 latched -> bit=1 sinks LOW (<0.3 V), bit=0 stays 24 V
    expected_q = [1, 0, 1, 0, 0, 1, 0, 1]  # Q0..Q7 = LSB..MSB of 0xA5
    for i, bit in enumerate(expected_q):
        v = _sample(vs, t, f"q{i}", 89e-6)
        if bit:
            assert v < 0.35, (i, v)
        else:
            assert abs(v - 24.0) < 0.2, (i, v)
    # With OE_B=HIGH (95 us), all open-drain outputs turn OFF (24 V)
    for i in range(8):
        assert abs(_sample(vs, t, f"q{i}", 95e-6) - 24.0) < 0.2
    # With SRCLR_B=LOW (104 us), shift register clears -> QH_P goes LOW
    assert _sample(vs, t, "qh_p", 104e-6) < 0.2
