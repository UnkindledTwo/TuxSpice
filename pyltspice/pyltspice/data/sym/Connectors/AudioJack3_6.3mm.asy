Version 4
SymbolType CELL
RECTANGLE Normal -48 -48 48 48
LINE Normal 64 -32 -18 -32
LINE Normal -18 -32 -26 -20
LINE Normal -26 -20 -34 -32
LINE Normal 64 0 0 0
LINE Normal 0 0 -6 10
LINE Normal -6 10 -12 0
RECTANGLE Normal -48 22 -32 42
LINE Normal -32 32 64 32
TEXT 44 -40 Right 0 T
TEXT 44 -8 Right 0 R
TEXT 44 24 Right 0 S
WINDOW 0 0 -62 Center 2
WINDOW 3 0 62 Center 2
SYMATTR Value AudioJack3_6.3mm
SYMATTR Prefix X
SYMATTR SpiceModel AudioJack3_6.3mm
SYMATTR SpiceLine VAMP=0.1 VAMP_R=0.1 FREQ=1k ROUT=10k IMAX=10m PLUGGED=1
SYMATTR ModelFile tuxspice_connectors.lib
SYMATTR Description KiCad-style 6.3mm (1/4 inch) TRS stereo audio jack (T, R, S). Independent Tip (VAMP, FREQ, VDC, PHASE, IAMP, IDC, ROUT, IMAX) and Ring (VAMP_R, FREQ_R, VDC_R, PHASE_R, IAMP_R, IDC_R, ROUT_R, IMAX_R) voltage/current sources when PLUGGED=1; passive Hi-Z when PLUGGED=0 or amplitudes are 0.
PIN 64 -32 NONE 0
PINATTR PinName T
PINATTR SpiceOrder 1
PIN 64 0 NONE 0
PINATTR PinName R
PINATTR SpiceOrder 2
PIN 64 32 NONE 0
PINATTR PinName S
PINATTR SpiceOrder 3
