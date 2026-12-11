Version 4
SymbolType CELL
RECTANGLE Normal -80 -80 80 80
WINDOW 0 0 -96 Center 2
WINDOW 3 0 96 Center 2
SYMATTR Value AT24C128
SYMATTR Prefix X
SYMATTR SpiceModel AT24C128
SYMATTR ModelFile tuxspice_robotistan_interface.lib
SYMATTR Description 128-kbit I2C serial EEPROM behavioural model (bus loading & open-drain ACK). TuxSpice model.
PIN -80 -48 LEFT 8
PINATTR PinName A0
PINATTR SpiceOrder 1
PIN -80 -16 LEFT 8
PINATTR PinName A1
PINATTR SpiceOrder 2
PIN -80 16 LEFT 8
PINATTR PinName A2
PINATTR SpiceOrder 3
PIN -80 48 LEFT 8
PINATTR PinName WP
PINATTR SpiceOrder 4
PIN 80 -16 RIGHT 8
PINATTR PinName SDA
PINATTR SpiceOrder 5
PIN 80 16 RIGHT 8
PINATTR PinName SCL
PINATTR SpiceOrder 6
PIN 0 -80 TOP 8
PINATTR PinName VCC
PINATTR SpiceOrder 7
PIN 0 80 BOTTOM 8
PINATTR PinName GND
PINATTR SpiceOrder 8
