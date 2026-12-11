Version 4
SymbolType CELL
RECTANGLE Normal -96 -80 96 80
WINDOW 0 0 -96 Center 2
WINDOW 3 0 0 Center 2
SYMATTR Value L293D
SYMATTR Prefix X
SYMATTR SpiceModel L293D
SYMATTR ModelFile tuxspice_drivers.lib
SYMATTR Description Quad half-H / full H-bridge motor driver (600 mA, internal clamp diodes, ~1.2 V Vsat). TuxSpice model.
PIN -96 -48 LEFT 8
PINATTR PinName IN1
PINATTR SpiceOrder 1
PIN -96 0 LEFT 8
PINATTR PinName IN2
PINATTR SpiceOrder 2
PIN -96 48 LEFT 8
PINATTR PinName EN
PINATTR SpiceOrder 3
PIN 96 -32 RIGHT 8
PINATTR PinName OUT1
PINATTR SpiceOrder 4
PIN 96 32 RIGHT 8
PINATTR PinName OUT2
PINATTR SpiceOrder 5
PIN -32 -80 TOP 8
PINATTR PinName VS
PINATTR SpiceOrder 6
PIN 32 -80 TOP 8
PINATTR PinName VSS
PINATTR SpiceOrder 7
PIN 0 80 BOTTOM 8
PINATTR PinName GND
PINATTR SpiceOrder 8
