Version 4
SymbolType CELL
LINE Normal -48 -48 -28 -48
CIRCLE Normal -28 -52 -20 -44
LINE Normal 28 -64 48 -64
CIRCLE Normal 20 -68 28 -60
LINE Normal 28 -32 48 -32
CIRCLE Normal 20 -36 28 -28
LINE Normal -20 -49 20 -63
LINE Normal -48 48 -28 48
CIRCLE Normal -28 44 -20 52
LINE Normal 28 32 48 32
CIRCLE Normal 20 28 28 36
LINE Normal 28 64 48 64
CIRCLE Normal 20 60 28 68
LINE Normal -20 47 20 33
LINE Normal 0 -56 0 40 1
WINDOW 0 0 -84 Bottom 2
WINDOW 3 0 86 Top 2
WINDOW 39 0 116 Top 1
SYMATTR Value DPDT_Switch
SYMATTR Prefix X
SYMATTR SpiceModel DPDT_Switch
SYMATTR ModelFile tuxspice_switches.lib
SYMATTR SpiceLine STATE=0 Ron=10m Roff=100Meg
SYMATTR Description Double-pole double-throw (DPDT) ganged mechanical switch. STATE=0 connects COMk-Ak, STATE=1 connects COMk-Bk. TuxSpice model.
PIN -48 -48 BOTTOM 6
PINATTR PinName COM1
PINATTR SpiceOrder 1
PIN 48 -64 BOTTOM 4
PINATTR PinName A1
PINATTR SpiceOrder 2
PIN 48 -32 TOP 4
PINATTR PinName B1
PINATTR SpiceOrder 3
PIN -48 48 BOTTOM 6
PINATTR PinName COM2
PINATTR SpiceOrder 4
PIN 48 32 BOTTOM 4
PINATTR PinName A2
PINATTR SpiceOrder 5
PIN 48 64 TOP 4
PINATTR PinName B2
PINATTR SpiceOrder 6
