"""Which encrypted model files exist, which symbols use them, and which examples need them."""
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .. import config
from ..model.textio import decode

FAMILIES = [   # (family, regex on the symbol description), first match wins
    ("ldo", r"(?i)\bLDO\b|low[- ]dropout|linear regulator|\bregulator\b.*\blinear\b"),
    ("buckboost", r"(?i)buck[- ]boost|inverting|SEPIC|\bCuk\b"),
    ("boost", r"(?i)boost|step[- ]up"),
    ("buck", r"(?i)buck|step[- ]down|µModule|uModule|Silent Switcher"),
    ("adc", r"(?i)\bADC\b|analog[- ]to[- ]digital"),
    ("dac", r"(?i)\bDAC\b|digital[- ]to[- ]analog"),
    ("reference", r"(?i)reference"),
    ("comparator", r"(?i)comparator"),
    ("opamp", r"(?i)op[- ]?amp|amplifier"),
    ("switch", r"(?i)switch|multiplexer|\bmux\b"),
    ("hotswap", r"(?i)hot[- ]swap|surge|ideal diode|circuit breaker|eFuse|protect"),
    ("charger", r"(?i)charger|battery"),
    ("led", r"(?i)\bLED\b"),
]


@dataclass
class Part:
    model_file: str                       # e.g. LT8640.sub
    symbols: list = field(default_factory=list)       # symbol paths relative to lib/sym
    subckt: str = ""                      # Value2 / Value of the first symbol
    description: str = ""
    pins: list = field(default_factory=list)          # [(SpiceOrder, PinName)] sorted
    family: str = "other"
    examples: list = field(default_factory=list)


def encrypted_files():
    out = []
    for p in sorted(config.SUB_DIR.rglob("*")):
        if p.is_file():
            with open(p, "rb") as f:
                if b"<Binary File>" in f.read(64):
                    out.append(p)
    return out


def _symattrs(text):
    attrs = {}
    for m in re.finditer(r"(?m)^SYMATTR (\S+) ?(.*?)\r?$", text):
        attrs.setdefault(m.group(1), m.group(2))
    pins, cur = [], None
    for line in text.splitlines():
        if line.startswith("PIN "):
            cur = {}
            pins.append(cur)
        elif line.startswith("PINATTR ") and cur is not None:
            k, _, v = line[8:].partition(" ")
            cur[k] = v.strip()
    return attrs, sorted((int(p["SpiceOrder"]), p.get("PinName", "")) for p in pins
                         if p.get("SpiceOrder", "").isdigit())


def classify(description):
    for fam, rx in FAMILIES:
        if re.search(rx, description):
            return fam
    return "other"


def build():
    parts = {p.name.lower(): Part(p.name) for p in encrypted_files()}
    by_symbol = {}
    for asy in sorted(config.SYM_DIR.rglob("*.asy")):
        attrs, pins = _symattrs(decode(asy.read_bytes())[0])
        mf = attrs.get("ModelFile") or attrs.get("SpiceModel") or ""
        part = parts.get(Path(mf.replace("\\", "/")).name.lower())
        if part is None:
            continue
        part.symbols.append(str(asy.relative_to(config.SYM_DIR)))
        if not part.subckt:
            v2 = attrs.get("Value2", "").strip()
            part.subckt = (v2 if v2 and "=" not in v2.split()[0] else "") or attrs.get("Value") or asy.stem
            part.description = attrs.get("Description", "")
            part.pins = pins
            part.family = classify(part.description)
        by_symbol[asy.stem.lower()] = part
    rx = re.compile(r"(?m)^SYMBOL (\S+)")
    for asc in sorted(config.EXAMPLES_DIR.rglob("*.asc")):
        for name in set(rx.findall(decode(asc.read_bytes())[0])):
            part = by_symbol.get(name.replace("\\", "/").split("/")[-1].lower())
            if part is not None:
                part.examples.append(str(asc.relative_to(config.EXAMPLES_DIR)))
    return sorted(parts.values(), key=lambda p: (-len(p.examples), p.model_file))


def save(parts, path):
    Path(path).write_text(json.dumps([asdict(p) for p in parts], indent=1))


def load(path):
    return [Part(**d) for d in json.loads(Path(path).read_text())]


def summary(parts):
    fam = defaultdict(lambda: [0, 0, 0])
    for p in parts:
        f = fam[p.family]
        f[0] += 1
        f[1] += bool(p.symbols)
        f[2] += len(p.examples)
    return dict(sorted(fam.items(), key=lambda kv: -kv[1][2]))
