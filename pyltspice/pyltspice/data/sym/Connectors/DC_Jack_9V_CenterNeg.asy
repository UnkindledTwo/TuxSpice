Version 4
SymbolType CELL
RECTANGLE Normal -48 -48 48 64
RECTANGLE Normal -48 -44 -38 -20
LINE Normal -38 -44 -14 -44
LINE Normal -38 -20 -14 -20
CIRCLE Normal -29 -37 -19 -27
CIRCLE Normal -26 -34 -22 -30
LINE Normal -19 -32 64 -32
LINE Normal -24 -20 -24 0
LINE Normal -24 0 64 0
LINE Normal 64 32 -4 32
LINE Normal -4 32 -4 0
LINE Normal -10 10 -4 0
LINE Normal 2 10 -4 0
LINE Normal -10 10 2 10
TEXT 44 -40 Right 0 TIP (-)
TEXT 44 -8 Right 0 SLV (+)
TEXT 44 24 Right 0 SW
TEXT 0 50 Center 0 9VDC (-C+)
WINDOW 0 0 -62 Center 2
WINDOW 3 0 78 Center 2
SYMATTR Value DC_Jack_9V_CenterNeg
SYMATTR Prefix X
SYMATTR SpiceModel DC_Jack_9V_CenterNeg
SYMATTR SpiceLine V=9 IMAX=1 PLUGGED=1
SYMATTR ModelFile tuxspice_connectors.lib
SYMATTR Description Powered 9V DC center-negative switched barrel jack (Boss/pedal style). Drives V across SLEEVE(+) and TIP(-) with Rser=50m, current limit IMAX, optional DC current I, and opens SLEEVE-SW when PLUGGED=1; Hi-Z and closes SLEEVE-SW (10m) when PLUGGED=0 for battery failover.
PIN 64 -32 NONE 0
PINATTR PinName TIP
PINATTR SpiceOrder 1
PIN 64 0 NONE 0
PINATTR PinName SLEEVE
PINATTR SpiceOrder 2
PIN 64 32 NONE 0
PINATTR PinName SW
PINATTR SpiceOrder 3
