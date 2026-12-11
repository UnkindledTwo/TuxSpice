Version 4
SymbolType CELL
LINE Normal -48 -80 -28 -80
CIRCLE Normal -28 -84 -20 -76
LINE Normal 28 -96 48 -96
CIRCLE Normal 20 -100 28 -92
LINE Normal 28 -64 48 -64
CIRCLE Normal 20 -68 28 -60
LINE Normal -20 -81 20 -95
LINE Normal -48 0 -28 0
CIRCLE Normal -28 -4 -20 4
LINE Normal 28 -16 48 -16
CIRCLE Normal 20 -20 28 -12
LINE Normal 28 16 48 16
CIRCLE Normal 20 12 28 20
LINE Normal -20 -1 20 -15
LINE Normal -48 80 -28 80
CIRCLE Normal -28 76 -20 84
LINE Normal 28 64 48 64
CIRCLE Normal 20 60 28 68
LINE Normal 28 96 48 96
CIRCLE Normal 20 92 28 100
LINE Normal -20 79 20 65
LINE Normal 0 -120 0 72 1
LINE Normal -20 -120 20 -120
RECTANGLE Normal -14 -134 14 -120
LINE Normal -14 -134 -10 -138
LINE Normal -10 -138 10 -138
LINE Normal 10 -138 14 -134
LINE Normal -48 -128 -14 -128
WINDOW 0 0 -150 Bottom 2
WINDOW 3 0 120 Top 2
WINDOW 39 0 150 Top 1
SYMATTR Value 3PDT_Footswitch_Ctrl
SYMATTR Prefix X
SYMATTR SpiceModel 3PDT_Footswitch_Ctrl
SYMATTR ModelFile tuxspice_switches.lib
SYMATTR SpiceLine Vth=0.5 Ron=10m Roff=100Meg
SYMATTR Description Voltage-controlled 3PDT guitar pedal footswitch for mid-transient bypass switching. V(CTRL)<Vth engages A (bypass), V(CTRL)>Vth engages B (effect). TuxSpice model.
PIN -48 -80 BOTTOM 6
PINATTR PinName COM1
PINATTR SpiceOrder 1
PIN 48 -96 BOTTOM 4
PINATTR PinName A1
PINATTR SpiceOrder 2
PIN 48 -64 TOP 4
PINATTR PinName B1
PINATTR SpiceOrder 3
PIN -48 0 BOTTOM 6
PINATTR PinName COM2
PINATTR SpiceOrder 4
PIN 48 -16 BOTTOM 4
PINATTR PinName A2
PINATTR SpiceOrder 5
PIN 48 16 TOP 4
PINATTR PinName B2
PINATTR SpiceOrder 6
PIN -48 80 BOTTOM 6
PINATTR PinName COM3
PINATTR SpiceOrder 7
PIN 48 64 BOTTOM 4
PINATTR PinName A3
PINATTR SpiceOrder 8
PIN 48 96 TOP 4
PINATTR PinName B3
PINATTR SpiceOrder 9
PIN -48 -128 BOTTOM 6
PINATTR PinName CTRL
PINATTR SpiceOrder 10
