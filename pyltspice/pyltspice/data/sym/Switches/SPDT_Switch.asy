Version 4
SymbolType CELL
LINE Normal -48 0 -28 0
CIRCLE Normal -28 -4 -20 4
LINE Normal 28 -16 48 -16
CIRCLE Normal 20 -20 28 -12
LINE Normal 28 16 48 16
CIRCLE Normal 20 12 28 20
LINE Normal -20 -1 20 -15
WINDOW 0 0 -36 Bottom 2
WINDOW 3 0 38 Top 2
WINDOW 39 0 68 Top 1
SYMATTR Value SPDT_Switch
SYMATTR Prefix X
SYMATTR SpiceModel SPDT_Switch
SYMATTR ModelFile tuxspice_switches.lib
SYMATTR SpiceLine STATE=0 Ron=10m Roff=100Meg
SYMATTR Description Single-pole double-throw (SPDT) mechanical switch. STATE=0 connects COM-A, STATE=1 connects COM-B. TuxSpice model.
PIN -48 0 BOTTOM 6
PINATTR PinName COM
PINATTR SpiceOrder 1
PIN 48 -16 BOTTOM 4
PINATTR PinName A
PINATTR SpiceOrder 2
PIN 48 16 TOP 4
PINATTR PinName B
PINATTR SpiceOrder 3
