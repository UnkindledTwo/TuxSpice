Version 4
SymbolType CELL
RECTANGLE Normal -96 -64 96 64
WINDOW 0 0 -80 Center 2
WINDOW 3 0 80 Center 2
SYMATTR Value A3955
SYMATTR Prefix X
SYMATTR SpiceModel A3955
SYMATTR ModelFile tuxspice_robotistan_interface.lib
SYMATTR Description Full-bridge PWM motor driver with current regulation (1.5 A). TuxSpice model.
PIN -96 -32 LEFT 8
PINATTR PinName PHASE
PINATTR SpiceOrder 1
PIN -96 0 LEFT 8
PINATTR PinName ENABLE
PINATTR SpiceOrder 2
PIN -96 32 LEFT 8
PINATTR PinName VREF
PINATTR SpiceOrder 3
PIN 96 32 RIGHT 8
PINATTR PinName SENSE
PINATTR SpiceOrder 4
PIN 96 -32 RIGHT 8
PINATTR PinName OUTA
PINATTR SpiceOrder 5
PIN 96 0 RIGHT 8
PINATTR PinName OUTB
PINATTR SpiceOrder 6
PIN -32 -64 TOP 8
PINATTR PinName VBB
PINATTR SpiceOrder 7
PIN 32 -64 TOP 8
PINATTR PinName VDD
PINATTR SpiceOrder 8
PIN 0 64 BOTTOM 8
PINATTR PinName GND
PINATTR SpiceOrder 9
