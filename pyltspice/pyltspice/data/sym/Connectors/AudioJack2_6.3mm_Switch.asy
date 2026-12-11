Version 4
SymbolType CELL
RECTANGLE Normal -48 -48 48 48
LINE Normal 64 -32 -16 -32
LINE Normal -16 -32 -24 -20
LINE Normal -24 -20 -32 -32
LINE Normal 64 0 4 0
LINE Normal 4 0 4 -32
LINE Normal -2 -22 4 -32
LINE Normal 10 -22 4 -32
LINE Normal -2 -22 10 -22
RECTANGLE Normal -48 22 -32 42
LINE Normal -32 32 64 32
TEXT 44 -40 Right 0 T
TEXT 44 -8 Right 0 TN
TEXT 44 24 Right 0 S
WINDOW 0 0 -62 Center 2
WINDOW 3 0 62 Center 2
SYMATTR Value AudioJack2_6.3mm_Switch
SYMATTR Prefix X
SYMATTR SpiceModel AudioJack2_6.3mm_Switch
SYMATTR SpiceLine VAMP=0.1 FREQ=1k ROUT=10k IMAX=10m PLUGGED=1
SYMATTR ModelFile tuxspice_connectors.lib
SYMATTR Description KiCad-style 6.3mm (1/4 inch) switched TS mono audio jack (T, TN, S). Outputs user-defined audio voltage (VAMP, FREQ, VDC, PHASE, ROUT, IMAX) and/or current (IAMP, IDC) and opens T-TN when PLUGGED=1; Hi-Z and closes T-TN (10m) when PLUGGED=0.
PIN 64 -32 NONE 0
PINATTR PinName T
PINATTR SpiceOrder 1
PIN 64 0 NONE 0
PINATTR PinName TN
PINATTR SpiceOrder 2
PIN 64 32 NONE 0
PINATTR PinName S
PINATTR SpiceOrder 3
