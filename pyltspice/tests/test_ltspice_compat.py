"""Real LTspice compatibility tests for TuxSpice .asc/.asy outputs and .lib models."""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from pyltspice.clonegen import ltspice
from pyltspice.model import asc, asy
from pyltspice.sim.rawfile import read_raw
from pyltspice.ui.symbol_window import (
    create_symbol_from_schematic,
    format_asy,
    write_asy,
)

MODELS_DIR = Path(__file__).resolve().parents[1] / "pyltspice" / "data" / "models"

_XSPICE_RE = re.compile(
    r"\b(adc_bridge|dac_bridge|d_dff|d_and|d_or|d_nand|d_nor|d_xor|d_xnor|"
    r"d_inverter|d_osc|d_srff|d_tff|d_jkff|d_fdiv|d_dlatch|s_xfer)\b",
    re.I,
)
_TEMPER_RE = re.compile(r"\btemper\b", re.I)

_VALID_ASC_KW = {
    "Version",
    "SHEET",
    "WIRE",
    "FLAG",
    "IOPIN",
    "SYMBOL",
    "WINDOW",
    "SYMATTR",
    "TEXT",
    "LINE",
    "RECTANGLE",
    "CIRCLE",
    "ARC",
    "DATAFLAG",
}
_VALID_ASY_KW = {
    "Version",
    "SymbolType",
    "LINE",
    "RECTANGLE",
    "CIRCLE",
    "ARC",
    "TEXT",
    "WINDOW",
    "SYMATTR",
    "PIN",
    "PINATTR",
}


def _wine_ltspice_available() -> bool:
    if shutil.which("wine") is None:
        return False
    exe_rel = ltspice.EXE[3:]
    for root in (ltspice.PREFIX, Path.home() / ".wine"):
        if (root / "drive_c" / exe_rel).exists():
            return True
    return False


needs_wine_ltspice = pytest.mark.skipif(
    not _wine_ltspice_available(),
    reason="Real LTspice under Wine prefix not available",
)


def test_tuxspice_libs_ltspice_syntax_lint():
    """All bundled tuxspice_*.lib files must use LTspice-compatible SPICE syntax."""
    libs = sorted(MODELS_DIR.glob("tuxspice_*.lib"))
    assert libs, f"No tuxspice_*.lib files found in {MODELS_DIR}"

    errors: list[str] = []
    for lib in libs:
        depth = 0
        for lineno, raw in enumerate(lib.read_text(encoding="latin-1").splitlines(), 1):
            s = raw.strip()
            if not s or s.startswith("*"):
                continue
            code = s.split(";", 1)[0]
            if re.match(r"^\.subckt\b", code, re.I):
                depth += 1
            elif re.match(r"^\.ends\b", code, re.I):
                depth -= 1
                if depth < 0:
                    errors.append(f"{lib.name}:{lineno}: unmatched .ends")
            if "?" in code:
                errors.append(
                    f"{lib.name}:{lineno}: C-style ternary '?' (use if(cond, a, b)): {s}"
                )
            if "&&" in code or "||" in code:
                errors.append(
                    f"{lib.name}:{lineno}: ngspice-only '&&'/'||' operator: {s}"
                )
            if _TEMPER_RE.search(code):
                errors.append(
                    f"{lib.name}:{lineno}: ngspice-only 'temper' (use 'temp'): {s}"
                )
            if _XSPICE_RE.search(code):
                errors.append(f"{lib.name}:{lineno}: XSPICE-only primitive: {s}")
        if depth != 0:
            errors.append(f"{lib.name}: unbalanced .subckt/.ends (final depth={depth})")

    assert not errors, "LTspice compatibility lint failures:\n" + "\n".join(errors)


def test_generated_asc_and_asy_ltspice_format(tmp_path):
    """TuxSpice-generated .asc and .asy files must conform to LTspice syntax."""
    sch = asc.Schematic(
        items=[
            asc.SymbolInst("voltage", 0, 0, "R0", attrs={"InstName": "V1", "Value": "5"}),
            asc.SymbolInst("res", 96, 0, "R90", attrs={"InstName": "R1", "Value": "1k"}),
            asc.SymbolInst("res", 96, 16, "M0", attrs={"InstName": "R2", "Value": "1k"}),
            asc.Wire(80, 16, 80, 32),
            asc.Wire(0, 96, 0, 112),
            asc.Wire(0, 112, 80, 112),
            asc.Flag(0, 112, "0"),
            asc.Flag(80, 16, "vout", iopin="Out"),
            asc.Text(0, 160, "Left", 2, "!.op"),
            asc.Text(0, 192, "Left", 2, ";Divider comment"),
        ]
    )
    asc_path = tmp_path / "divider.asc"
    sch.save(asc_path)
    raw_asc = asc_path.read_text(encoding="latin-1")
    asc_lines = raw_asc.splitlines()
    assert asc_lines[0] == "Version 4"
    assert asc_lines[1].startswith("SHEET ")
    for line in asc_lines:
        kw = line.split(" ", 1)[0]
        assert kw in _VALID_ASC_KW, f"Unexpected .asc keyword: {line!r}"

    reloaded_sch = asc.load_asc(asc_path)
    assert reloaded_sch.to_text() == sch.to_text()

    # Hierarchical BLOCK symbol from schematic: must NOT emit Prefix or Value
    # (real LTspice treats BLOCK symbols with Prefix/Value as external subckts).
    blk = create_symbol_from_schematic(sch, name="divider")
    assert blk.symbol_type == "BLOCK"
    assert "Prefix" not in blk.attrs
    assert "Value" not in blk.attrs
    blk_path = write_asy(blk, tmp_path / "divider.asy")
    blk_lines = blk_path.read_text(encoding="latin-1").splitlines()
    assert blk_lines[0] == "Version 4"
    assert blk_lines[1] == "SymbolType BLOCK"
    for line in blk_lines:
        kw = line.split(" ", 1)[0]
        assert kw in _VALID_ASY_KW, f"Unexpected .asy keyword: {line!r}"
        assert not line.startswith("SYMATTR Prefix "), "BLOCK symbol must not have Prefix"

    # Custom CELL symbol with ModelFile
    cell = asy.Symbol(
        name="custom_sw",
        symbol_type="CELL",
        shapes=[asy.Shape("RECTANGLE", [-48, -32, 48, 32], 0)],
        windows={
            0: asy.Window(-48, -48, "Left", 2),
            3: asy.Window(-48, 48, "Left", 2),
        },
        attrs={
            "Prefix": "X",
            "Value": "SPDT_Switch",
            "ModelFile": "tuxspice_switches.lib",
        },
        pins=[
            asy.Pin(-48, 0, "LEFT", 8, {"PinName": "COM", "SpiceOrder": "1"}),
            asy.Pin(48, -16, "RIGHT", 8, {"PinName": "A", "SpiceOrder": "2"}),
            asy.Pin(48, 16, "RIGHT", 8, {"PinName": "B", "SpiceOrder": "3"}),
        ],
    )
    cell_path = write_asy(cell, tmp_path / "custom_sw.asy")
    reloaded_cell = asy.load_asy(cell_path)
    assert format_asy(reloaded_cell) == format_asy(cell)


def _run_ltspice_asc(workdir: Path, asc_name: str, timeout: float = 25):
    ltspice.ensure_prefix()
    env = dict(os.environ, WINEPREFIX=str(ltspice.PREFIX), WINEDEBUG="-all")
    env.pop("DISPLAY", None)
    proc = subprocess.run(
        ["wine", ltspice.EXE, "-b", asc_name],
        cwd=workdir,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
    )
    stem = Path(asc_name).stem
    logp = workdir / f"{stem}.log"
    log = (
        logp.read_bytes().decode(
            "utf-16-le" if logp.read_bytes()[1:2] == b"\0" else "latin-1",
            errors="replace",
        )
        if logp.exists()
        else ""
    )
    rawp = workdir / f"{stem}.raw"
    plots = read_raw(rawp) if rawp.exists() else []
    return proc.returncode, log, plots


def _node_voltage(plots, node: str) -> float:
    p = plots[0]
    target = f"v({node.lower()})"
    for i, name in enumerate(p.names()):
        if name.lower() == target:
            return float(p.data[i][0].real)
    raise AssertionError(f"Node {node!r} not found in {p.names()}")


@needs_wine_ltspice
def test_real_ltspice_wine_asc_hier_and_custom_lib():
    """Run TuxSpice-generated .asc, hierarchical BLOCK .asy, and custom .lib in real LTspice."""
    ltspice.RUN_DIR.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="lt-compat-", dir=ltspice.RUN_DIR))
    try:
        # 1. Hierarchical sub-schematic + SymbolWindow-generated BLOCK .asy
        sub = asc.Schematic(
            items=[
                asc.SymbolInst("res", 0, 0, "R0", attrs={"InstName": "R1", "Value": "1k"}),
                asc.SymbolInst("res", 0, 96, "R0", attrs={"InstName": "R2", "Value": "1k"}),
                asc.Wire(16, 96, 16, 112),
                asc.Wire(16, 16, 0, 16),
                asc.Flag(0, 16, "IN", iopin="In"),
                asc.Wire(16, 112, 64, 112),
                asc.Flag(64, 112, "OUT", iopin="Out"),
                asc.Flag(16, 192, "0"),
            ]
        )
        sub.save(d / "halfdiv.asc")
        blk = create_symbol_from_schematic(sub, name="halfdiv")
        write_asy(blk, d / "halfdiv.asy")
        in_pin = next(p for p in blk.pins if p.name == "IN")
        out_pin = next(p for p in blk.pins if p.name == "OUT")

        top_hier = asc.Schematic(
            items=[
                asc.SymbolInst("voltage", -160, 0, "R0", attrs={"InstName": "V1", "Value": "10"}),
                asc.Flag(-160, 96, "0"),
                asc.SymbolInst("halfdiv", 0, 16, "R0", attrs={"InstName": "X1"}),
                asc.Wire(-160, 16, in_pin.x, 16 + in_pin.y),
                asc.Flag(out_pin.x, 16 + out_pin.y, "vout"),
                asc.Text(0, 160, "Left", 2, "!.op"),
            ]
        )
        top_hier.save(d / "top_hier.asc")
        rc, log, plots = _run_ltspice_asc(d, "top_hier.asc")
        assert rc == 0, f"LTspice failed on hierarchical .asc:\n{log}"
        assert plots, f"No .raw output from hierarchical .asc:\n{log}"
        assert abs(_node_voltage(plots, "vout") - 5.0) < 1e-3

        # 2. Custom CELL .asy + TuxSpice tuxspice_switches.lib (SPDT_Switch STATE=1)
        shutil.copy(MODELS_DIR / "tuxspice_switches.lib", d / "tuxspice_switches.lib")
        sw_sym = asy.Symbol(
            name="spdt_test",
            symbol_type="CELL",
            shapes=[asy.Shape("RECTANGLE", [-48, -32, 48, 32], 0)],
            windows={
                0: asy.Window(-48, -48, "Left", 2),
                3: asy.Window(-48, 48, "Left", 2),
            },
            attrs={
                "Prefix": "X",
                "Value": "SPDT_Switch",
                "SpiceLine": "STATE=1",
                "ModelFile": "tuxspice_switches.lib",
            },
            pins=[
                asy.Pin(-48, 0, "LEFT", 8, {"PinName": "COM", "SpiceOrder": "1"}),
                asy.Pin(48, -16, "RIGHT", 8, {"PinName": "A", "SpiceOrder": "2"}),
                asy.Pin(48, 16, "RIGHT", 8, {"PinName": "B", "SpiceOrder": "3"}),
            ],
        )
        write_asy(sw_sym, d / "spdt_test.asy")

        top_sw = asc.Schematic(
            items=[
                asc.SymbolInst("voltage", -160, 0, "R0", attrs={"InstName": "V1", "Value": "5"}),
                asc.Flag(-160, 96, "0"),
                asc.SymbolInst("spdt_test", 0, 16, "R0", attrs={"InstName": "S1"}),
                asc.Wire(-160, 16, -48, 16),
                # Load resistors on A (48, 0) and B (48, 32)
                asc.SymbolInst("res", 96, -16, "R0", attrs={"InstName": "Ra", "Value": "1k"}),
                asc.Wire(48, 0, 112, 0),
                asc.Flag(112, 0, "va"),
                asc.Flag(112, 80, "0"),
                asc.SymbolInst("res", 160, 16, "R0", attrs={"InstName": "Rb", "Value": "1k"}),
                asc.Wire(48, 32, 176, 32),
                asc.Flag(176, 32, "vb"),
                asc.Flag(176, 112, "0"),
                asc.Text(0, 160, "Left", 2, "!.op"),
            ]
        )
        top_sw.save(d / "top_sw.asc")
        rc, log, plots = _run_ltspice_asc(d, "top_sw.asc")
        assert rc == 0, f"LTspice failed on custom .asy + .lib:\n{log}"
        assert plots, f"No .raw output from custom .asy + .lib:\n{log}"
        assert _node_voltage(plots, "va") < 0.01
        assert abs(_node_voltage(plots, "vb") - 5.0) < 0.01
    finally:
        shutil.rmtree(d, ignore_errors=True)
