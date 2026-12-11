Version 4
SymbolType CELL
RECTANGLE Normal -72 -72 78 72
RECTANGLE Normal -66 -66 72 66 2
RECTANGLE Normal -54 -52 -42 -44
RECTANGLE Normal -54 -4 -42 4
RECTANGLE Normal -54 44 -42 52
RECTANGLE Normal -6 -52 6 -44
RECTANGLE Normal -6 -4 6 4
RECTANGLE Normal -6 44 6 52
RECTANGLE Normal 42 -52 54 -44
RECTANGLE Normal 42 -4 54 4
RECTANGLE Normal 42 44 54 52
LINE Normal -48 -44 -48 -4 1
LINE Normal 0 -44 0 -4 1
LINE Normal 48 -44 48 -4 1
WINDOW 0 0 -84 Bottom 2
WINDOW 3 0 84 Top 2
WINDOW 39 0 114 Top 1
SYMATTR Value 3PDT_Footswitch_3x3
SYMATTR Prefix X
SYMATTR SpiceModel 3PDT_Footswitch_3x3
SYMATTR ModelFile tuxspice_switches.lib
SYMATTR SpiceLine STATE=0 Ron=10m Roff=100Meg
SYMATTR Description 3PDT guitar pedal footswitch in physical 3x3 lug-grid layout (cols 1-2-3, 4-5-6, 7-8-9; commons 2,5,8). STATE=0 connects 2-1/5-4/8-7, STATE=1 connects 2-3/5-6/8-9. TuxSpice model.
PIN -48 -48 LEFT 10
PINATTR PinName 1
PINATTR SpiceOrder 1
PIN -48 0 LEFT 10
PINATTR PinName 2
PINATTR SpiceOrder 2
PIN -48 48 LEFT 10
PINATTR PinName 3
PINATTR SpiceOrder 3
PIN 0 -48 LEFT 10
PINATTR PinName 4
PINATTR SpiceOrder 4
PIN 0 0 LEFT 10
PINATTR PinName 5
PINATTR SpiceOrder 5
PIN 0 48 LEFT 10
PINATTR PinName 6
PINATTR SpiceOrder 6
PIN 48 -48 LEFT 10
PINATTR PinName 7
PINATTR SpiceOrder 7
PIN 48 0 LEFT 10
PINATTR PinName 8
PINATTR SpiceOrder 8
PIN 48 48 LEFT 10
PINATTR PinName 9
PINATTR SpiceOrder 9
