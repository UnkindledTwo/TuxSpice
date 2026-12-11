Version 4
SymbolType CELL
RECTANGLE Normal -48 -48 48 48
LINE Normal -64 -16 -24 -16
LINE Normal -64 16 -24 16
LINE Normal -24 -16 -24 -8
LINE Normal -24 8 -24 16
LINE Normal -32 -8 -16 -8
LINE Normal -32 -8 -24 8
LINE Normal -16 -8 -24 8
LINE Normal -32 8 -16 8
LINE Normal -8 -6 6 -2
LINE Normal 2 -5 6 -2
LINE Normal 1 0 6 -2
LINE Normal -8 6 6 10
LINE Normal 2 7 6 10
LINE Normal 1 12 6 10
LINE Normal 48 -32 64 -32
LINE Normal 48 0 64 0
LINE Normal 48 32 64 32
WINDOW 0 0 -56 Bottom 2
WINDOW 3 0 56 Top 2
SYMATTR Value H11L1
SYMATTR Prefix X
SYMATTR SpiceModel H11L1
SYMATTR ModelFile tuxspice_optos.lib
SYMATTR Description Schmitt-trigger inverting open-collector optocoupler (A K VCC VO GND, If_on ~1.6 mA, If_off ~1.2 mA). TuxSpice model.
PIN -64 -16 LEFT 8
PINATTR PinName A
PINATTR SpiceOrder 1
PIN -64 16 LEFT 8
PINATTR PinName K
PINATTR SpiceOrder 2
PIN 64 -32 RIGHT 8
PINATTR PinName VCC
PINATTR SpiceOrder 3
PIN 64 0 RIGHT 8
PINATTR PinName VO
PINATTR SpiceOrder 4
PIN 64 32 RIGHT 8
PINATTR PinName GND
PINATTR SpiceOrder 5
