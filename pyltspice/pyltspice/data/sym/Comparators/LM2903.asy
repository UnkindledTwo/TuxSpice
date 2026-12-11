Version 4
SymbolType CELL
LINE Normal -32 32 32 64
LINE Normal 32 64 -32 96
LINE Normal -32 96 -32 32
LINE Normal 0 32 0 48
LINE Normal 0 80 0 96
LINE Normal -27 48 -19 48
LINE Normal -27 80 -19 80
LINE Normal -23 76 -23 84
WINDOW 0 16 32 Left 2
WINDOW 3 16 96 Left 2
SYMATTR Value LM2903
SYMATTR Prefix X
SYMATTR SpiceModel LM2903
SYMATTR ModelFile tuxspice_robotistan_analog.lib
SYMATTR Description Automotive dual open-collector comparator (one section), 2-36 V, pulls OUT to V- when In+ < In-. TuxSpice behavioural model.
PIN -32 80 NONE 0
PINATTR PinName In+
PINATTR SpiceOrder 1
PIN -32 48 NONE 0
PINATTR PinName In-
PINATTR SpiceOrder 2
PIN 0 32 NONE 0
PINATTR PinName V+
PINATTR SpiceOrder 3
PIN 0 96 NONE 0
PINATTR PinName V-
PINATTR SpiceOrder 4
PIN 32 64 NONE 0
PINATTR PinName OUT
PINATTR SpiceOrder 5
