Version 4
SymbolType CELL
RECTANGLE Normal -64 -64 64 64
WINDOW 0 0 -80 Center 2
WINDOW 3 0 80 Center 2
SYMATTR Value CD4053B
SYMATTR Prefix X
SYMATTR SpiceModel CD4053B
SYMATTR ModelFile tuxspice_logic_ext.lib
SYMATTR Description CMOS triple 2-channel bilateral analog multiplexer/demultiplexer (one section, 3-15 V). TuxSpice behavioural model.
PIN -64 -32 LEFT 8
PINATTR PinName COM
PINATTR SpiceOrder 1
PIN 64 -32 RIGHT 8
PINATTR PinName X0
PINATTR SpiceOrder 2
PIN 64 32 RIGHT 8
PINATTR PinName X1
PINATTR SpiceOrder 3
PIN -64 0 LEFT 8
PINATTR PinName SEL
PINATTR SpiceOrder 4
PIN -64 32 LEFT 8
PINATTR PinName INH
PINATTR SpiceOrder 5
PIN 0 -64 TOP 8
PINATTR PinName VDD
PINATTR SpiceOrder 6
PIN 0 64 BOTTOM 8
PINATTR PinName VSS
PINATTR SpiceOrder 7
