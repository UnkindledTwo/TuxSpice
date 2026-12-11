Version 4
SymbolType CELL
RECTANGLE Normal -80 -80 80 80
WINDOW 0 0 -96 Center 2
WINDOW 3 0 0 Center 2
SYMATTR Value AD623
SYMATTR Prefix X
SYMATTR SpiceModel AD623
SYMATTR ModelFile tuxspice_analog_ics.lib
SYMATTR Description Single-supply rail-to-rail instrumentation amplifier, G = 1 + 100k / Rg. TuxSpice behavioural model.
PIN -80 -48 LEFT 8
PINATTR PinName IN-
PINATTR SpiceOrder 1
PIN -80 -16 LEFT 8
PINATTR PinName IN+
PINATTR SpiceOrder 2
PIN -80 16 LEFT 8
PINATTR PinName RG1
PINATTR SpiceOrder 3
PIN -80 48 LEFT 8
PINATTR PinName RG2
PINATTR SpiceOrder 4
PIN 0 -80 TOP 8
PINATTR PinName V+
PINATTR SpiceOrder 5
PIN 0 80 BOTTOM 8
PINATTR PinName V-
PINATTR SpiceOrder 6
PIN 80 -16 RIGHT 8
PINATTR PinName OUT
PINATTR SpiceOrder 7
PIN 80 32 RIGHT 8
PINATTR PinName REF
PINATTR SpiceOrder 8
