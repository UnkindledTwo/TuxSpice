Version 4
SymbolType CELL
RECTANGLE Normal -48 -32 48 32
LINE Normal -48 0 -20 0
LINE Normal 20 0 48 0
LINE Normal -20 0 16 -14
LINE Normal 0 -32 0 -48
LINE Normal 0 32 0 48
LINE Normal -32 32 -32 48
CIRCLE Normal -24 -4 -16 4
CIRCLE Normal 16 -4 24 4
WINDOW 0 16 -48 Left 2
WINDOW 3 16 48 Left 2
SYMATTR Value CD4066B
SYMATTR Prefix X
SYMATTR SpiceModel CD4066B
SYMATTR ModelFile tuxspice_cd4000.lib
SYMATTR Description CMOS quad bilateral analog switch (one section, 3-15 V). TuxSpice behavioural model.
PIN -48 0 LEFT 8
PINATTR PinName IN
PINATTR SpiceOrder 1
PIN 48 0 RIGHT 8
PINATTR PinName OUT
PINATTR SpiceOrder 2
PIN -32 48 BOTTOM 8
PINATTR PinName CTRL
PINATTR SpiceOrder 3
PIN 0 -48 TOP 8
PINATTR PinName VDD
PINATTR SpiceOrder 4
PIN 0 48 BOTTOM 8
PINATTR PinName VSS
PINATTR SpiceOrder 5
