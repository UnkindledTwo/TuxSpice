Version 4
SymbolType CELL
RECTANGLE Normal -96 -64 96 64
WINDOW 0 0 -80 Center 2
WINDOW 3 0 0 Center 2
SYMATTR Value LM2576-ADJ
SYMATTR Prefix X
SYMATTR SpiceModel LM2576-ADJ
SYMATTR ModelFile tuxspice_robotistan_analog.lib
SYMATTR Description 3 A, 52 kHz Simple Switcher step-down buck regulator, adjustable (Vfb = 1.23 V). TuxSpice behavioural model.
PIN -96 -32 LEFT 8
PINATTR PinName VIN
PINATTR SpiceOrder 1
PIN 96 -32 RIGHT 8
PINATTR PinName OUT
PINATTR SpiceOrder 2
PIN 0 64 BOTTOM 8
PINATTR PinName GND
PINATTR SpiceOrder 3
PIN 96 32 RIGHT 8
PINATTR PinName FB
PINATTR SpiceOrder 4
PIN -96 32 LEFT 8
PINATTR PinName ON_OFF
PINATTR SpiceOrder 5
