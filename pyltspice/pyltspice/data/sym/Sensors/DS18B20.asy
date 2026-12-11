Version 4
SymbolType CELL
RECTANGLE Normal -80 -48 80 48
WINDOW 0 0 -64 Center 2
WINDOW 3 0 0 Center 2
SYMATTR Value DS18B20
SYMATTR Prefix X
SYMATTR SpiceModel DS18B20
SYMATTR ModelFile tuxspice_robotistan_analog.lib
SYMATTR Description 1-Wire digital temperature sensor behavioural interface (open-drain DQ presence pulse & TEMP_C input). TuxSpice behavioural model.
PIN 0 -48 TOP 8
PINATTR PinName VDD
PINATTR SpiceOrder 1
PIN 80 0 RIGHT 8
PINATTR PinName DQ
PINATTR SpiceOrder 2
PIN 0 48 BOTTOM 8
PINATTR PinName GND
PINATTR SpiceOrder 3
PIN -80 0 LEFT 8
PINATTR PinName TEMP_C
PINATTR SpiceOrder 4
