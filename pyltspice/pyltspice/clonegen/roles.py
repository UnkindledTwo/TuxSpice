"""Pin roles from LTspice symbol pin names (VIN, SW, FB, EN/UV, TR/SS...), per channel."""
import re

# role -> regex on the pin name with its channel digits stripped; first match wins
ROLE_RX = [
    ("gnd", r"P?GND|SGND|AGND|DGND|VSS|GND_?\w*|EP|PAD"),
    ("tg", r"TG|HG|DRVH|DH"),
    ("bg", r"BG|LG|DRVL|DL"),
    ("sw", r"SW|LX|PH"),
    ("bst", r"BST|BOOST|BOOT|CB|CBOOT"),
    ("vin", r"P?VIN|SVIN|AVIN|PVIN|VIN_?\w*|IN|SUP|VDDH"),
    ("bias", r"BIAS|VBIAS|EXTVCC|VCNTRL"),
    ("intvcc", r"INTVCC|DRVCC|VCC|INTV_?CC|VDD|VREG|VCC_?INT|V2P5"),
    ("fb", r"FB|VFB|FB_?\w*|FB/VOS|FB/VO|FB/VOUT|BUCKFB|VOS|VOSNS|VOSENSE|VSENSE|VOSET|ADJ|VADJ"),
    ("en", r"_?SHDN|EN|ENBUCK|EN/UVLO?|EN/UV|RUN|ON|EN/SS|RUN/SS"),
    ("ss", r"SS|SSTT|TRSS|TR/SS|TRACK/SS|SS/TR|TRK/SS"),
    ("trk", r"TRK|TRACK"),
    ("rt", r"RT|FREQ|RT/SYNC|FSET|ROSC"),
    ("pg", r"PG|PGOOD|_?PGOOD|PWRGD|POK|_?RESET|_?RST"),
    ("ith", r"ITH|VC|COMP|ITH/RUN"),
    ("mode", r"MODE|SYNC|SYNC/MODE|MODE/SYNC|SYNC/SPRD|MODE/PLLIN|PLLIN|PLLIN/MODE|FCB|SYNC/FCB"),
    ("vout", r"VOUT|OUT|OUTS|BUCKOUT|VO|SENSE\+?|VOUT_?S|OUTPUT"),
    ("sense", r"VOUT_SENSE"),
    ("set", r"SET|VSET"),
    ("byp", r"BYP|REF/BYP|REFCAP|REF"),
    ("ilim", r"ILIM|IMAX"),
    ("pgfb", r"PGFB"),
]


def split_channel(name: str):
    """'SW2' -> ('SW', '2'); 'PGOOD1' -> ('PGOOD', '1'); 'VIN' -> ('VIN', '')."""
    n = name.upper().strip()
    m = re.fullmatch(r"(.*?[A-Z/_+-])(\d+)", n)
    if m and not m.group(1).endswith(("V", "-")) or m and m.group(1) in ("PVIN", "SW", "FB", "EN"):
        return m.group(1), m.group(2)
    return n, ""


def role_of(name: str):
    base, ch = split_channel(name)
    for role, rx in ROLE_RX:
        if re.fullmatch(rx, base):
            # "EN/SS" and "RUN/SS" serve both; the enable role is the one that matters most
            return role, ch
    return None, ch


def map_pins(pins):
    """[(order, name)] -> {channel: {role: [order, ...]}} plus a list of unmapped pins.
    Pins without a channel digit (VIN, GND, RT, MODE) are shared and filed under ''."""
    chans, unknown = {}, []
    for order, name in pins:
        role, ch = role_of(name)
        if role is None:
            unknown.append((order, name))
            continue
        if role in ("gnd", "vin", "intvcc", "bias", "rt", "mode"):
            ch = ""        # GND1/GND2, VIN1/VIN2: the same net, numbered only for layout
        chans.setdefault(ch, {}).setdefault(role, []).append(order)
    return chans, unknown


def channels(pins):
    """Channel ids that have their own switch node ('' for single-channel parts)."""
    chans, _ = map_pins(pins)
    out = [c for c, r in chans.items() if "sw" in r]
    return sorted(out) or ([""] if "sw" in chans.get("", {}) else [])
