# Packet engines, revision 4

[Examples](../examples/stdlib) · [Assembler](assembly.md) ·
[RTL](../src/packet_engine.v) · [Pin tests](../test/packet_checks.py) ·
[Physical results](sram-banks.md)

A channel runs one program at a time. A packet operation takes the SRAM port
until it finishes or a guard interrupts it. The other channel continues to run.
A single lane can take turns sending and receiving. Use two lanes for independent
transmit and receive clocks.

## Build and load programs

Run from the project root. These commands produce images for the existing
nibble-based interface.

```sh
make
target/release/pec assemble usb_button -o usb_button.bin
target/release/pec assemble sni_match -o sni_match.bin
target/release/pec assemble sni_reply -o sni_reply.bin
```

On the board, load the SNI responder as follows. Wire the external interface
as described below before enabling the chip. Substitute the USB image on
one lane for the USB demo.

```python
from host import from_board
chip = from_board(tt)
assert chip.revision() >= 4
for lane, path in [(0, "sni_reply.bin"), (1, "sni_match.bin")]:
    with open(path, "rb") as f:
        chip.load(lane, f.read())
chip.start_both()
```

The loader rejects packet images on older engines before clearing a loaded
program. Images with only ordinary instructions, WATCH or earlier transfer
descriptors continue to work. The private images in the early feasibility
experiment are incompatible with this encoding.

## Shared memory and lifetime

Each channel has 2,048 bytes of SRAM. Its program starts at address zero,
occupying eight bytes per row. A program of N rows may access bytes 8N
through 2047. Packet addresses are byte offsets and need no alignment.
The loader writes both 32-bit banks together. The packet engine clocks
the bank selected by address bit 2. For writes, a bit mask selects one
of its four bytes. Reads select the returning byte with the saved offset.
See [SRAM bank clocks](architecture.md#sram-bank-clocks).

* `store_packet address=512 data=61626364` writes exactly four literal bytes. Omitting
  `data` writes one byte from TX. `read_packet address=512` copies one
  byte to RX. Use ordinary copy, compare, dispatch and register operations
  on that byte.
* `fill_packet address=512 length=4` consumes four bytes from the TX queue, stalling if empty.
  `drain_packet address=512 length=4` copies four bytes into the RX queue, stalling if full.
  Either can use WATCH for a deadline. With the host driver, start first,
  then call `send_bytes` or `receive_bytes` so the hardware can make progress.
* `receive_packet address=512 capacity=1518` receives one frame. Include check bytes in
  capacity. An Ethernet frame can use 1,518 bytes at address 512, leaving
  room for 64 instructions. An eight-byte USB data packet needs ten bytes.
* `send_packet address=512 length=4` reads four bytes from SRAM. For USB supply a PID such as
  `pid=0xc3` or `pid=tx`. A zero length is meaningful for USB. The
  serializer prefetches data, so host FIFO service is outside wire timing.
* Omitting `length` in `send_packet` or `drain_packet` uses the committed
  payload length from the most recent valid reception at the specified address. A missing or
  mismatched commit faults. Edit a validated frame in place to reuse its
  length with a fresh checksum. A new receive, stop, clear, reset or start
  invalidates the previous receive metadata.

Reception is speculative until validation. A failed or interrupted frame
can leave bytes in SRAM but has no committed length and sends no data to the
host FIFO. Explicit reads and fixed-length drains are raw access, including
stale or uninitialized bytes. The program must initialize its buffers,
separate pending replies from receive data and check status before using
raw bytes. There is no automatic rollback or allocation. Use separate
regions for a pending TX report and the next RX transaction.

## Physical interface

P0–P3 are local indices. Add four for channel 1. All receive inputs go
through the existing two synchronizer stages. External clocks are sampled as
data. There are no new clock domains. The packet engine releases every pin
between transmissions, on stop, timeout, fault, deselection or reset. Pull
enable signals inactive externally. Entering any packet instruction clears
the old static pin drives.

| `link` mode | RX | TX |
| --- | --- | --- |
| `nrz`, `nrzi`, `manchester` | P0 sliced data, P1 high for the whole frame | P0 data, P1 high during frame |
| `external` | P0 rising clock, P1 data, P2 valid | P0 rising clock in, P1 data out, P2 enable out |
| `usb` | P0 D+ sense, P1 D− sense, P3 available to program | P0 D+ logic, P1 D− logic, P2 high enables transmitter |
| `ethernet` | P0 sliced Manchester, P1 carrier | P0 Manchester, P1 active |
| `sni` | P0 RX_CLK, P1 RXD, P2 CRS | P0 TX_CLK in, P1 TXD, P2 TX_EN, optional P3 COL |

For USB use a low-speed transceiver and external direction control to share
the two drive/sense wires safely. Provide a D− pull-up and appropriate
protection and level translation. For Ethernet use a compatible PHY, magnetics
and configuration circuitry. The [DP83848-EP serial mode](https://www.ti.com/lit/ds/symlink/dp83848-ep.pdf#page=40)
is an example. Board timing and compatibility need measurement. The clock
high time can be as short as 20 ns. The core period is 16.666 ns. Test
both sampling aperture and transmit setup at the PHY. Neither digital
interface can directly drive a cable.

## Encoding and framing

Raw mode parameters include bit period (4–255 core clocks, even for Manchester),
MSB first, line inversion, a sync octet and NRZI stuffing after 1–7 ones.
With no sync octet, valid must identify the first cell. A sync search
accepts a match at any bit alignment. RX ends when valid falls. Set the
period even when external mode uses sampled edges for timing. NRZI toggles
on a zero. A Manchester one is low then high. The decoder identifies the
midpoint, skips the intervening boundary and recenters. The NRZI receiver
recenters on transitions. Reject missing transitions and invalid framing in
the application as well as checking the integrity result.

For example, the following program receives an inverted, MSB-first raw
frame with a custom sync byte and a reflected CRC-8. It publishes only a
validated payload, then halts.

```asm
link mode=nrz period=12 msb=1 invert=1 sync=0x96
crc width=8 taps=0x8c seed=0x5a
receive_packet address=512 capacity=256
nop when=byte:0xff:0 miss=stop
drain_packet address=512
stop: halt
```

Raw CRC settings persist across mode changes until reconfigured or restarted.
Width zero disables the check. Widths 1–32 support TX. Raw RX needs a whole
number of check bytes. The serial update shifts right and XORs the reflected
tap mask if the low state bit differs from the incoming logical bit. TX
emits the low bit first after final XOR, independent of payload byte order.
RX checks the final register against the configured residue. Cover body
bits only, omitting sync and inserted bits. The framed profiles override
these settings.

### Low-speed USB

At 60 MHz each bit takes 40 clocks. The engine generates or detects SYNC,
checks PID complement, inserts or removes stuffed zeros, drives SE0 for
80 clocks and J for 40 on transmit, and enforces a programmable response
delay from the received end of SE0. Default delay is 120 clocks. Program
execution may add latency, so check the actual response with the external
transceiver. Refer to the [USB 2.0 timing rules](https://www.alsa-project.org/files/pub/manuals/usb/usb_20.pdf#page=196).

Token TX uses the low 11 bits of two little-endian bytes and appends CRC5.
Token RX retains both bytes, including the upper five check bits of byte 1.
Mask those bits for endpoint comparisons. Data PIDs use 0–8 bytes with
CRC16. Handshakes contain no body. SOF and unsupported PIDs require program
policy. The receiver classifies SE0 lasting at least 150 clocks as reset,
then waits for J. A standalone EOP can report keep-alive.

`usb_button` stores its descriptors in spare RAM. EP0 handles the tested
device, configuration, HID and report descriptor reads, address and
configuration status stages, GET_STATUS, GET_CONFIGURATION, GET_INTERFACE,
GET_REPORT and the default SET_IDLE request. Address changes wait for ACK.
EP1 reports the button on P3 and retains both data and the DATA0/DATA1 toggle
until ACK. `usb_nak` is a smaller address-zero IN responder.

This is a demonstration of an HID enumeration path. It assumes the request
lengths and layouts in the tests, including the nine-byte configuration
prefix. It does not implement every Chapter 9 or HID request, general
wLength truncation, nonzero idle scheduling, suspend/resume policy or remote
wakeup. Use assigned identifiers in place of the simulation VID/PID.
There is no claim of USB certification or a tested physical connection.

### Ethernet

The two framed Ethernet modes insert a preamble and SFD, pad the body to
60 bytes, append reflected CRC32 and wait 96 bit times after a transmission.
RX searches for SFD and accepts 64–1518 bytes including FCS. The committed
length omits FCS and retains padding. The timed Manchester mode uses three
clocks per half-bit. SNI consumes one bit per synchronized rising edge of
the external clock. After the two-stage synchronizer detects a TX tick,
the falling edge of the gated packet clock registers TXD and TX_EN.
The next rising edge advances the serializer and CRC for that same tick.
This saves half a core cycle and holds the last FCS bit until the next TX tick.
Use an external PHY configured for the intended link. Optional collision
detection aborts TX. There is no half-duplex jam/backoff state machine.

* `sni_match` and `sni_reply` recognize an experimental 0x88B5 frame from
  02:00:00:00:00:02 to 02:00:00:00:00:01 with payload prefix PING, then
  return PONG with source and destination reversed. A four-phase handshake
  uses the existing peer flags. The RX lane pauses during the exchange.
* `ether_echo` handles arbitrary source and destination fields on one timed
  Manchester lane. It filters the EtherType, swaps the addresses in SRAM
  and regenerates FCS after the delay in its program.
* `sni_tx` and `manchester_tx` take 60 body bytes from the host. Build an
  image with a different `length` in `ethernet.tx(...)` for another size. The matching
  receive programs discard invalid frames and publish one body before
  halting. Poll `packet_status` for size and drain as soon as size becomes
  nonzero. Waiting for HALT before draining more than eight bytes deadlocks.

Wire-speed serialization does not guarantee continuous line-rate frame
service. Admission, filtering, retries and queue service depend on programs
and the host. No IP or TCP stack is included.

## Status and binary format

A normal packet instruction replaces RX with its result. A receive returns
a status byte. META and READ return data. SEND returns zero or collision.
Check the command 1 debug nibbles 9–12 with `packet_status(channel)` at a
stable packet boundary. They return the last receive status or transmit
collision, size and busy flag. Busy includes FIFO backpressure and gaps.

| Code | Meaning |
| ---: | --- |
| 0 | Success or no result yet |
| 1 | Framing, PID, length, alignment or Manchester error |
| 2 | CRC mismatch |
| 3 | Buffer capacity or profile length exceeded |
| 4 | Expected stuffed zero was missing |
| 5 | Bad USB sync |
| 6 | USB reset followed by idle |
| 7 | USB keep-alive |
| 8 | Collision detected with checking enabled |

Malformed commands, address overlap, out-of-range lengths, unvalidated
length reuse and illegal TX sizes fault the lane. WATCH preemption has
priority. Prior memory writes remain in memory. An incomplete descriptor
does not release a valid frame automatically.

All packet rows have bits 12..8 set, bits 3..1 equal to 7, next PC in
63..56 and operation in 7..4. Unused fields should be zero. Option is bit 0.
Address is 23..13 and count is 34..24. Count is 11 bits, up to 2,047
bytes, subject to available memory.

| Op | Fields |
| ---: | --- |
| 0 | 14..13 NRZ/NRZI/Manchester/external, 15 framed, 16 MSB, 17 invert, 20..18 stuff, 28..21 period, 29 sync enable, 37..30 sync, 45..38 turnaround, 46 collision enable |
| 1 | CRC taps 44..13, width 50..45 |
| 2, 3, 4 | CRC seed, final XOR and residue respectively in 44..13 |
| 5 | RX address and capacity |
| 6 | TX address and count, PID 42..35, bit 43 selects TX as PID, option reuses length |
| 7 | Store 55..24 low byte first, option writes only TX |
| 8 | Read byte at address |
| 9 | Host TX FIFO to RAM, address and count |
| 10 | RAM to host RX FIFO, address and count, option reuses length |
| 11 | Selector 15..13 in order of status, length low, length high, PID, valid, base low and base high |
