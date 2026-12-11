Version 4
SymbolType CELL
RECTANGLE Normal -80 -64 80 64
WINDOW 0 0 -80 Center 2
WINDOW 3 0 80 Center 2
SYMATTR Value DS1302
SYMATTR Prefix X
SYMATTR SpiceModel DS1302
SYMATTR ModelFile tuxspice_robotistan_interface.lib
SYMATTR Description 3-wire trickle-charge Real-Time Clock with VCC2/VCC1 power switchover. TuxSpice model.
PIN -80 32 LEFT 8
PINATTR PinName VCC1
PINATTR SpiceOrder 1
PIN 0 -64 TOP 8
PINATTR PinName VCC2
PINATTR SpiceOrder 2
PIN -80 -32 LEFT 8
PINATTR PinName X1
PINATTR SpiceOrder 3
PIN -80 0 LEFT 8
PINATTR PinName X2
PINATTR SpiceOrder 4
PIN 0 64 BOTTOM 8
PINATTR PinName GND
PINATTR SpiceOrder 5
PIN 80 -32 RIGHT 8
PINATTR PinName CE
PINATTR SpiceOrder 6
PIN 80 0 RIGHT 8
PINATTR PinName IO
PINATTR SpiceOrder 7
PIN 80 32 RIGHT 8
PINATTR PinName SCLK
PINATTR SpiceOrder 8
