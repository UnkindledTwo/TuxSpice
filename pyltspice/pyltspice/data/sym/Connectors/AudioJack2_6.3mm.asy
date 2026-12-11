Version 4
SymbolType CELL
RECTANGLE Normal -48 -48 48 48
LINE Normal 64 -32 -16 -32
LINE Normal -16 -32 -24 -20
LINE Normal -24 -20 -32 -32
RECTANGLE Normal -48 22 -32 42
LINE Normal -32 32 64 32
TEXT 44 -40 Right 0 T
TEXT 44 24 Right 0 S
TEXT -4 2 Center 0 6.3mm TS
WINDOW 0 0 -62 Center 2
WINDOW 3 0 62 Center 2
SYMATTR Value AudioJack2_6.3mm
SYMATTR Prefix X
SYMATTR SpiceModel AudioJack2_6.3mm
SYMATTR SpiceLine VAMP=0.1 FREQ=1k ROUT=10k IMAX=10m PLUGGED=1
SYMATTR ModelFile tuxspice_connectors.lib
SYMATTR Description KiCad-style 6.3mm (1/4 inch) TS mono audio jack (T, S). Outputs user-defined audio voltage (VAMP, FREQ, VDC, PHASE, ROUT, IMAX) and/or current (IAMP, IDC) in .op/.dc/.ac/.tran when PLUGGED=1; passive Hi-Z when PLUGGED=0 or VAMP=0 VDC=0 IAMP=0 IDC=0.
PIN 64 -32 NONE 0
PINATTR PinName T
PINATTR SpiceOrder 1
PIN 64 32 NONE 0
PINATTR PinName S
PINATTR SpiceOrder 2
