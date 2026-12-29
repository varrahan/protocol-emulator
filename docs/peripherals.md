# A register read that recovers on its own

The [sensor program](../examples/sensor.pe) reads register 1 of a simulated
device at 0x50. The expected ID is 0x42. A single START command launches
both channels. Channel 0 issues START, address+W, pointer, repeated START,
address+R, reads the byte, NACKs it and issues STOP. The watchdog allows
180 µs per attempt, including acquisition, clock stretching and cleanup.
A failed attempt gets one retry. Only the final result is published.

| RX0 result | Meaning |
| --- | --- |
| 0x42 | Expected ID, including after a successful retry |
| 0xE1 | Address, register or read address rejected |
| 0xE2 | Deadline expired or bus clear failed |
| 0xE3 | Unexpected ID |

The program waits for RX space before attempting the read. That initial
wait is unbounded. If SDA starts low with SCL high, each attempt generates
up to nine clock pulses with SDA released. Once SDA comes back it issues a
STOP and checks bus-free time. A target holding SCL low prevents a guaranteed
STOP. The deadline releases the local drivers. This is a single-controller
bus with pull-ups on P0 (SCL) and P1 (SDA). Use a compatible digital interface.
See [NXP UM10204 §3.1.16](https://www.nxp.com/docs/en/user-guide/UM10204.pdf).

## Reproduce

Run in the project environment after setup. These are functional tests at 60 MHz.

```sh
make rtl-programs
target/release/pec compile examples/sensor.pe --report -o sensor.bin
make test COCOTB_TEST_FILTER=peripheral_checks
python -m pytest -q test/test_sensor.py
```

The [external target model](../tools/sensor_model.py) resolves the bus at each
clock and decodes register, address and direction from pin edges. It has
no access to the channel PC or instruction memory. Scenarios include clock
stretching, NACK in three phases, wrong ID, transient failures and stuck lines.
[Hardware tests](../test/peripheral_checks.py) decode the peer's SPI or custom
output. A separate loopback ties both lanes to the same two wires, running
the real controller and real target. An independent controller tests writes.

For board use with the [host adapter](../tools/host.py), select the project,
set the clock and copy the two images to the host. With an initialized
`chip`, load both programs before configuring the route.

```python
for lane, file in enumerate(("sensor.bin", "status_wire.bin")):
    with open(file, "rb") as f:
        chip.load(lane, f.read())
chip.set_fifo_route(0)
chip.start_both()
```

Channel 1 can use `target/release/rtl/bridge_spi_tx.bin` or
`target/release/rtl/status_wire.bin`. SPI uses mode 0, P0 clock, P1 MOSI,
P3 active-low select at 5 MHz on the second lane. The custom image uses
only uio[4]. A 48-clock high sync and 16 low precede eight MSB-first
32-clock cells. Each starts with 8 high clocks. A second 8-clock pulse
at offset 16 indicates a one. There is no protocol-specific hardware.
Stop the listening output channel before restarting the pair.

## Library profiles

Each [standard library example](../examples/stdlib) is compiled by `make`.
Drain RX before restarting one-shot programs. All measurements and
peer models here are digital simulations. No physical bus was attached.

* **i2c.read** accepts a 7-bit address, byte register, length 1–4,
  100 or 400 kHz, and timeout 1–65,535 clocks. RX holds 0 then data on
  success, only 1 on NACK or 2 on timeout. Reserve length+1 bytes. Data
  is staged in registers until STOP. This generic reader leaves retry
  policy to the caller. The sensor tree above demonstrates autonomous retry.
* **i2c.target** has four registers initialized from `initial`, most
  significant byte first, at each program start. A write sets a pointer
  from 0 to 3, then optionally writes consecutive bytes. A repeated START
  or subsequent read uses the saved pointer. Reads and writes wrap modulo
  four. Other addresses or invalid pointers get no ACK. The target waits
  for START and has a 1 ms watchdog on active phases. It does not stretch
  the clock or arbitrate for bus ownership.
* **can.tx** generates a [Classical CAN](https://www.tekeye.uk/downloads/can2spec.pdf)
  11-bit data frame with 0–8 payload bytes, most significant first. Recompile
  to change payload or ID. The compiler emits CRC-15 and stuff bits. TXD
  is P0, RXD is P1. Use a transceiver with recessive TXD bias when released.
  A frame starts after 11 recessive bit times. The nominal sample point is
  75%, with synchronization delay accounted for. RX gets 0 for ACK, 1 for
  missing ACK or 2 on arbitration loss. Only recessive identifier bits
  participate in loss detection. Rates must divide the clock into 16–372
  ticks per bit. This is a bench transmitter without resynchronization,
  error frames, automatic retries, extended IDs, CAN FD or general receive.
* **jtag.idcode** uses P0 TCK, P1 TMS, P2 TDI and P3 TDO. Five rising
  edges with TMS high reset the [TAP](https://onlinedocs.microchip.com/oxy/GUID-74F8229E-4C43-4FA0-BE7D-1AA303C6F8A4-en-US-6/GUID-4A877CE6-1E9A-4679-BE1B-11E7C5C25C31.html).
  The program enters Shift-DR, scans 32 bits and exits through Update-DR
  to idle. RX is four bytes, least significant first. Assumes a single
  device that selects IDCODE at reset. TCK needs 4–65,536 integral clocks
  per half-period. Check board timing and voltage levels before wiring.

## Verification boundaries

* `make test-formal` uses Yosys SAT. [The harness](../scripts/prove.py)
  reads the actual RTL into temporary files and cuts child modules at
  their interfaces. Cut outputs are unconstrained. The ring proof checks
  reset and one inductive step for every legal occupancy, pointer relation,
  byte sequence and simultaneous push/pop. Route admission, ownership of
  the two data paths and wake masks are checked separately. These local
  properties complement end-to-end backpressure and overflow tests.
* The channel checks use ideal clock enables. They check counter loading
  and countdown, preemption including coincident events, local driver
  release on interrupts and faults at issue or completion, and stationary
  pin/TX wait decisions. The packet proof checks validation and metadata.
  A check on the compiled Ethernet echo program exhausts all 256 status
  bytes at its receive branch. This does not prove arbitrary user firmware.
* Six deliberately broken copies must produce actual counterexamples
  covering FIFO order, deadline, wake mask, pin release, backpressure and
  integrity checking. No mutation touches the design files.
* `make test-sleep` compares all external outputs each falling edge against
  another RTL instance with only the shared sleep gate forced open. This
  is cycle-by-cycle regression evidence, not full sequential equivalence.
* `make test-rust` checks all 65,536 delay immediates in an optimized
  and unoptimized pin loop. It compares decoded action times and branch
  targets. Other forms of fusion and register allocation have separate tests.
* `make test-archive ARCHIVE=...` compares all six RTL digests with the
  archived manifest and checks the packaged netlist digest before functional
  simulation using the project's Icarus cell models. This does not re-route
  the design or replace static timing and precheck.
