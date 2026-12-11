Version 4
SymbolType CELL
RECTANGLE Normal -48 -40 48 40
RECTANGLE Normal -48 -28 -38 -4
LINE Normal -38 -28 -14 -28
LINE Normal -38 -4 -14 -4
CIRCLE Normal -29 -21 -19 -11
CIRCLE Normal -26 -18 -22 -14
LINE Normal -19 -16 64 -16
LINE Normal -24 -4 -24 16
LINE Normal -24 16 64 16
TEXT 44 -26 Right 0 TIP
TEXT 44 6 Right 0 SLV
WINDOW 0 0 -54 Center 2
WINDOW 3 0 54 Center 2
SYMATTR Value Barrel_Jack
SYMATTR Prefix X
SYMATTR SpiceModel Barrel_Jack
SYMATTR SpiceLine V=9 IMAX=1 PLUGGED=1
SYMATTR ModelFile tuxspice_connectors.lib
SYMATTR Description KiCad-style 2-pin DC barrel power jack (TIP=+, SLEEVE=-). Outputs user-defined DC voltage V (Rser=50m, smooth current limit IMAX) and optional DC current I when PLUGGED=1; Hi-Z when PLUGGED=0 or V=0 I=0.
PIN 64 -16 NONE 0
PINATTR PinName TIP
PINATTR SpiceOrder 1
PIN 64 16 NONE 0
PINATTR PinName SLEEVE
PINATTR SpiceOrder 2
