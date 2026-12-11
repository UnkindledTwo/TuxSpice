Version 4
SymbolType CELL
RECTANGLE Normal -48 -80 48 80
LINE Normal 64 -64 -18 -64
LINE Normal -18 -64 -26 -52
LINE Normal -26 -52 -34 -64
LINE Normal 64 -32 0 -32
LINE Normal 0 -32 0 -64
LINE Normal -6 -54 0 -64
LINE Normal 6 -54 0 -64
LINE Normal -6 -54 6 -54
LINE Normal 64 0 -2 0
LINE Normal -2 0 -8 10
LINE Normal -8 10 -14 0
LINE Normal 64 32 14 32
LINE Normal 14 32 14 0
LINE Normal 8 10 14 0
LINE Normal 20 10 14 0
LINE Normal 8 10 20 10
RECTANGLE Normal -48 54 -32 74
LINE Normal -32 64 64 64
TEXT 44 -72 Right 0 T
TEXT 44 -40 Right 0 TN
TEXT 44 -8 Right 0 R
TEXT 44 24 Right 0 RN
TEXT 44 56 Right 0 S
WINDOW 0 0 -94 Center 2
WINDOW 3 0 94 Center 2
SYMATTR Value AudioJack3_6.3mm_Switch
SYMATTR Prefix X
SYMATTR SpiceModel AudioJack3_6.3mm_Switch
SYMATTR SpiceLine VAMP=0.1 VAMP_R=0.1 FREQ=1k ROUT=10k IMAX=10m PLUGGED=1
SYMATTR ModelFile tuxspice_connectors.lib
SYMATTR Description KiCad-style 6.3mm (1/4 inch) switched TRS stereo audio jack (T, TN, R, RN, S). Independent Tip (VAMP, FREQ, VDC, PHASE, IAMP, IDC, ROUT, IMAX) and Ring (VAMP_R, FREQ_R, VDC_R, PHASE_R, IAMP_R, IDC_R, ROUT_R, IMAX_R) sources; opens T-TN & R-RN when PLUGGED=1, Hi-Z & closes switches (10m) when PLUGGED=0.
PIN 64 -64 NONE 0
PINATTR PinName T
PINATTR SpiceOrder 1
PIN 64 -32 NONE 0
PINATTR PinName TN
PINATTR SpiceOrder 2
PIN 64 0 NONE 0
PINATTR PinName R
PINATTR SpiceOrder 3
PIN 64 32 NONE 0
PINATTR PinName RN
PINATTR SpiceOrder 4
PIN 64 64 NONE 0
PINATTR PinName S
PINATTR SpiceOrder 5
