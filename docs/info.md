## How it works

The chip runs two programmable serial interfaces. Each channel owns four bidirectional pins, a 256-entry table of 64-bit rules, four byte registers, a byte ALU, timers, a loop counter, shift registers and separate eight-byte transmit and receive FIFOs. Channel 0 uses uio[3:0] and channel 1 uses uio[7:4]. Local pin P0 is the low bit of each group.

On each clock a channel can test a programmable pin abort and deadline in parallel with a normal rule. A pin abort takes priority over timeout, followed by the ordinary rule. Either event releases the channel pins and branches to its handler. A normal match can drive pins, shift bits, store or compare a byte, add or XOR data, and select a new rule. The clock target is 60 MHz. Serial rates depend on the program.

Revision 6 pauses the shared clock on stable, self-looping pin and TX waits when both channels can sleep. Host requests, pins used in a rule or WATCH guard, and any extra pins selected by the host wake the clock. Each channel has a four-bit extra mask that defaults to zero. After loading, select the stopped channel, send command 0 with data 4 plus the low two bits, then data 8 plus the high two bits. Command 0 with data 2 reads the mask.

Revision 5 can route either channel's RX FIFO to the other channel's TX FIFO. Both directions default to off. Load both programs before enabling routing. Configure routes with both channels stopped and start them together. Each enabled route owns the source RX and destination TX, leaving the other queues available to the host.

Revision 4 adds a clock-gated packet engine per channel. Programs can reserve spare SRAM bytes for complete frames, select line coding, set CRC parameters, validate before draining and respond locally. The USB button example uses low-speed signaling. Ethernet programs can work with raw digital Manchester symbols or a serial PHY.

Revision 3 adds autonomous two-phase transfers using an internal timer, external clock edges or a clock that can be stretched. A programmable pulse train uses one high time for each data bit value. A separate one-shot counter measures high or low pulses while the program runs. Command 7 with data 15 reports the revision. Use the matching host driver and assembler.

The host drives a request toggle on ui[7], a command on ui[6:4] and a nibble on ui[3:0]. Set the payload before toggling request and hold it until uo[7] follows. Read uo[6] for rejection, uo[5:4] for running channels and uo[3:0] for the reply. Start with request low. Assert active-low reset with the clock running before use. Reset or deselection releases pins and invalidates both programs.

## How to test

For a quick pin test, hold ui at zero during reset. After reset, send command 0 with data 0 to select channel 0, then command 1 with data 0 to clear it. Send each hexadecimal digit of `0000000000200000` in order as a separate command 2, including all leading zeros. Send command 1 with data 1. The first rule loops and drives uio[0] high. Check uo[4] is high. Send command 1 with data 2 to stop and release the pin.

For the UART-to-SPI bridge at 60 MHz, load bridge_uart_rx on channel 0 and bridge_spi_tx on channel 1. Select channel 0, issue command 1 with data 13, then command 1 with data 3. Send 2 Mbaud 8N1 UART to uio[0], idle high. Observe 5 MHz mode 0 SPI on uio[4] (SCK), uio[5] (MOSI) and uio[7] (active-low CS). Each byte travels internally and comes out MSB first under its own CS assertion.

For SPI loopback, use the host driver in tools/host.py to load the spi_mode0 image, connect uio[1] to uio[2], queue 0xD5, start channel 0 and read back 0xD5. The repository includes the assembler, UART, SPI, I²C, PS/2 and pulse timing examples, the complete rule format and simulation tests.

For PS/2 reception, load ps2_rx on channel 0 and start it with uio[0] as clock and uio[1] as data. The program listens for device-to-host frames and queues each byte with valid odd parity and a high stop bit. It leaves both lines released.

For the two-channel Ethernet example, load sni_reply on channel 0 and sni_match on channel 1. Start both with command 1 and data 3. The receive program checks a frame from a known peer and the transmit program returns a reply with a fresh FCS. The repository documents the pin map, frame contents, loopback tests and limitations.

## External hardware

USB requires a low-speed transceiver with output enable, independent receive sensing, the low-speed pull-up and suitable interface circuitry. Ethernet requires a compatible PHY and magnetics for a cable connection. Keep transmit enables pulled inactive while the pins are released. Never connect the digital pads directly to a cable.

Use a Tiny Tapeout board with a running clock and a host to load a program after every reset. Disable the host's bidirectional output drivers before starting. Use pull-ups on I²C and PS/2 lines, with level shifting where needed for 3.3 V I/O. Use logic-level UART signals. A logic analyzer is useful for timing measurements.
