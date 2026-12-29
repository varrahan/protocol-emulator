# Protocol standard library

Each [example](../examples/stdlib) is a complete program for one channel.
Use a profile for a FIFO driver, packet endpoint or autonomous responder.
For a custom sequence, call the [inline operations](#inline-operations) inside
a normal [protocol loop](language.md).

```text
protocol Sensor {
    clock 60MHz;
    use i2c.write(address=0x50, rate=400kHz);
}
```

Save the program as `sensor.pe`. From the repository root, build the image,
inspect its assembly and compare it with the corresponding golden image.

```sh
make
target/release/pec compile sensor.pe --report -o sensor.bin
target/release/pec compile sensor.pe -o sensor.asm
cmp sensor.bin test/golden/i2c_400k.bin
```

`use` follows `clock` and supplies the entire channel program. A profile owns
the pin map, registers, buffers, entry point and control flow. Use one per file.
Options are named and order-independent. Durations use `cycles`, `ns`, `us`,
`ms` or `s` and must resolve to whole clocks. Flags are 0 or 1. Pin numbers are
local to the channel. P0..P3 correspond to uio[0..3] or uio[4..7].

The [Rust library](../crates/compiler/src/stdlib) emits symbolic assembly. SPI targets expand
into high-level loops first, retaining dispatch alignment, register allocation
and reply timing analysis. The other profiles have fixed instruction schedules,
including waits for a host or external signal, error paths and one-shot halts.
Their reports show code and SRAM usage without a structured loop bound.
`--no-opt` leaves those schedules intact. In the [debugger](simulator.md)
the generated rows map to the `use` line. Break on a label or row to step
within the expansion.

## UART, SPI and I²C

The calls below show the defaults. A TX byte comes from the host. RX bytes
are available to the host through the [channel FIFOs](../tools/host.py).

| Profile | Operation |
| --- | --- |
| [`uart.tx(baud=115200, pin=P0)`](../examples/stdlib/uart_tx.pe) | 8N1, idle high. Pull and transmit bytes LSB first. |
| [`uart.rx(baud=115200, pin=P0)`](../examples/stdlib/uart_rx.pe) | Confirm the start at mid-bit. Publish each byte or halt on a bad stop. |
| [`spi.controller(mode=0, half=6cycles)`](../examples/stdlib/spi_mode0.pe) | Full duplex, one MSB-first TX byte and one RX byte per select. Modes 0 through 3. |
| [`spi.query(mode=0, half=10cycles, sample_delay=2cycles)`](../examples/stdlib/spi_query.pe) | Send a command, clock out zeros for eight more clocks under the same select and publish the second byte. |
| [`spi.responder(base=0xa0, replies=0x3ca5c35a, default=0xff, timeout=1ms)`](../examples/stdlib/spi_responder.pe) | Mode 0 target. Four aligned consecutive commands select packed reply bytes, high byte first. |
| [`spi.accumulator(timeout=1ms)`](../examples/stdlib/spi_accumulator.pe) | Mode 0 target. Add the command to a persistent byte modulo 256 and return the new sum. |
| [`i2c.write(address=0x50, rate=400kHz)`](../examples/stdlib/i2c_400k.pe) | Single controller, one byte per START. RX is 0 for both ACKs or 1 for an address or data NACK. |
| [`i2c.read(address=0x50, register=1, length=1, rate=400kHz, timeout=1ms)`](../examples/stdlib/i2c_read.pe) | Set register pointer, repeated START, read 1–4 bytes. RX status precedes successful data. |
| [`i2c.target(address=0x50, initial=0x00420000)`](../examples/stdlib/i2c_target.pe) | Four writable registers, pointer write, sequential read and wraparound. |
| [`can.tx(id=0x123, length=0, data=0, rate=500kHz)`](../examples/stdlib/can_tx.pe) | Classical base data frame, arbitration and ACK. |
| [`jtag.idcode(rate=1MHz)`](../examples/stdlib/jtag_idcode.pe) | Reset TAP and scan the 32-bit ID into RX. |

UART rounds the bit time to the nearest clock, with ties to even. It needs
4..65,536 clocks per bit. Above 8,192 clocks it uses timed rows. SPI uses
P0 SCK, P1 MOSI, P2 MISO and active-low P3 CS. Half periods accept
4..65,536 clocks. A query delay must fit in the second half and defaults
to zero for CPHA=1, which requires zero. A half period above 4,096 clocks
or delay above 15 uses timed rows. Targets abort on deselect and wait for
deselect after a timeout. Deadlines fit in 1..65,535 clocks.

I²C assumes a 60 MHz clock, pull-ups on P0 SCL and P1 SDA, a 7-bit address
and a rate of 100 or 400 kHz. The driver waits for clock stretching and
bus-free time. Only `i2c.write` omits the timeout. See [peripherals](peripherals.md)
for the new profiles, wiring, single-controller assumptions and tests.

## USB and Ethernet

These profiles target the revision 4 digital interfaces at 60 MHz.
See [packet wiring and limits](packets.md) for transceiver, PHY and
clock requirements. Packet buffers share the channel's 2 KiB SRAM with code.
The compiler checks both ends of the selected range. The optional `buffer`
address defaults to 512 for all packet profiles except the HID device, whose
descriptors, state and request storage have fixed locations.

| Profile | Operation |
| --- | --- |
| [`usb.nak(address=0, endpoint=0)`](../examples/stdlib/usb_nak.pe) | Respond to a valid low-speed IN matching the 7-bit device address and 4-bit endpoint. |
| [`usb.hid_button(vid=0xffff, product=1)`](../examples/stdlib/usb_button.pe) | Low-speed HID demonstration. EP0 handles the tested enumeration sequence. EP1 retains an active-high P3 button report and its PID until ACK. |
| [`ethernet.tx(phy=sni, length=60)`](../examples/stdlib/sni_tx.pe) | Read 1..1,514 body bytes from TX, frame, pad, transmit and halt. |
| [`ethernet.rx(phy=sni, capacity=1518)`](../examples/stdlib/sni_rx.pe) | Retry rejected frames. Publish one valid body including padding, then halt. Capacity is 64..1,518 bytes including FCS. |
| [`ethernet.echo(ethertype=0x88b5)`](../examples/stdlib/ether_echo.pe) | Filter Manchester frames, swap the MAC addresses and retransmit with a new FCS. |
| [`ethernet.match(request=0x50494e47)`](../examples/stdlib/sni_match.pe) | SNI lane 1. Match two MACs, EtherType and four request bytes, then signal lane 0. |
| [`ethernet.reply(response=0x504f4e47)`](../examples/stdlib/sni_reply.pe) | SNI lane 0. On a peer request, send the reversed header and four response bytes. |

USB uses P0 D+, P1 D− and P2 transmitter enable. The HID identifiers are
simulation placeholders. The [HID request set](packets.md#low-speed-usb)
covers specific transfers and lengths. It is a demonstration, with no claim
of full USB compliance or physical validation.

Choose `phy=manchester` for timed Manchester TX/RX on P0 data and P1 active.
SNI uses P0 clock, P1 data and P2 enable or carrier. The autonomous pair
shares defaults `local=0x020000000001`, `remote=0x020000000002` and
`ethertype=0x88b5`. Supply matching values on both channels. The default
request and response are PING and PONG in network byte order. Load both
programs before simultaneous start.

## Custom protocols

| Profile | Operation |
| --- | --- |
| [`custom.pulse_tx(pin=P0, period=75cycles, zero_high=21cycles, one_high=42cycles, bits=8, lsb=0)`](../examples/stdlib/pulse_tx.pe) | Pull one byte per train. Emit 1..8 fixed-period cells starting at the selected end of the byte. |
| [`custom.pulse_meter(pin=P0, minimum=3cycles, high=1)`](../examples/stdlib/pulse_meter.pe) | Capture one qualifying high or low pulse. Return the width in clocks, low byte first, then halt. |
| [`custom.ps2_rx(timeout=65535cycles)`](../examples/stdlib/ps2_rx.pe) | Sample P1 data on falling P0 clock edges. Check odd parity and stop. Discard incomplete or invalid frames. |
| [`custom.tx(length=4)`](../examples/stdlib/raw_tx.pe) | Buffer the required number of host bytes, send one raw frame and halt. |
| [`custom.rx(capacity=6)`](../examples/stdlib/raw_rx.pe) | Receive until a valid raw frame, publish its payload and halt. Include the check bytes in capacity. |

Raw profiles support `coding=nrz`, `nrzi`, `manchester` or `external`, with
NRZ as the default. Set `period=6cycles` (default, range 4..255, even for
Manchester), `msb=0`, `invert=0`, optional `sync` byte and `stuff=0` (1..7
for NRZI stuffing). Timed modes use P0 data and P1 valid. External mode uses
P0 clock, P1 data and P2 valid. CRC options `width`, `taps`, `seed`,
`xorout` and `residue` default to zero. Use reflected taps with the top
bit set. Width zero disables CRC. TX supports widths through 32 bits and RX
requires whole check bytes. See [raw coding](packets.md#encoding-and-framing).

```text
protocol FramedSensor {
    clock 60MHz;
    use custom.rx(coding=nrzi, period=12cycles, sync=0x96, stuff=3,
                  width=8, taps=0x8c, seed=0x5a, capacity=6);
}
```

For FIFO-backed packet transmission start the channel before sending the
body, so the engine can consume bytes while the host refills the FIFO.
Likewise drain the RX FIFO while the program runs. The eight-byte queue
can stall a larger frame until the host services it.

## Inline operations

`uart.send(output, byte, baud)` and
`custom.pulses(output, byte, period, zero_high, one_high)` take a literal,
variable or current RX byte. They share the profile generators and can be
combined with branches, repeats, [SPI operations](language.md) and guards.
They load the TX shifter directly and leave RX intact. UART drives one
idle clock before the start bit. Pulses send eight bits MSB first. Each
pulse width must be positive and shorter than the period. The period can
be up to 4,096 clocks and the one width up to 256 clocks.

```text
protocol Mixed {
    clock 60MHz;
    output TX = P2;
    output DATA = P1;
    budget 169cycles;
    loop {
        uart.send(TX, 0x96, 6000000);
        custom.pulses(DATA, 0xa5, 8cycles, 2cycles, 5cycles);
    }
}
```

At 60 MHz the loop uses one release clock, two UART setup clocks, 100 UART
bit clocks, one byte load and 65 clocks for pulse issue and output. The
[inline RTL test](../test/test.py) checks two full iterations.

## Verification

```sh
make test-tools test-rust
make test
```

[Compiler tests](../test/test_compiler.py) and
[profile tests](../test/test_stdlib.py) compare direct and reassembled bytes
against all 23 [golden images](../test/golden), with and
without optimization. The two additional raw examples use independently
written assembly sequences. The [serial](../test/test.py) and
[packet](../test/packet_checks.py) tests load the Rust-built examples through
the RTL host interface and check pins, timing, filtering and returned bytes.
The instruction simulator covers the serial engines. Packet wire behavior
is checked in RTL.
