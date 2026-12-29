# Protocol Emulator

**[Interactive trace lab](docs/protocol-lab.html)** ·
[Two-minute walkthrough with captions](docs/protocol-lab.mp4) ·
[Reproduce the experiments](docs/lab.md)

Download the HTML file and open it in a browser. In the I²C experiment,
leave **First NACK** selected and toggle **Attempts** between one and two.
The output changes from `0xE1` to `0x42`. Select **Output** to inspect the
single frame. Run `make lab` for live edits to the sensor program.

Two programmable channels for the
[Jane Street × Tiny Tapeout challenge](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/).
Each channel can run a match-action rule per clock or hold a transfer descriptor in its private
pair of 256 × 32 SRAM banks. Each also has four byte registers, an ALU, eight-byte TX
and RX FIFOs, parallel pin and timeout guards, autonomous shifting and an independent pulse-width counter. Load a new image to
change timing, pin roles or message handling. The chip starts empty after reset.

[Datasheet](docs/info.md) · [Architecture and rule format](docs/architecture.md) ·
[Protocol language](docs/language.md) · [Standard library](docs/stdlib.md) ·
[Behavior trees](docs/behavior-trees.md) ·
[Assembly language](docs/assembly.md) ·
[Simulator and debugger](docs/simulator.md) ·
[Programs](examples/stdlib) · [Tests](test/README.md) · [Physical design](docs/physical.md) · [SRAM power audit](docs/sram-power-audit.md)

The [sensor demonstration](docs/peripherals.md) reads a register, validates the
response and recovers from a stuck I²C bus without host commands. Its 193-row
[behavior tree](examples/sensor.pe) sends one result through the internal FIFO
route. A four-row SPI program or a ten-row [custom single-wire transmitter](examples/status_wire.asm)
reports the result. Both run on the same Revision 6 netlist.

Revision 6 pauses the core during stable pin and TX waits. The active rule
and WATCH guard select their own wake pins. The host can enable extra pins
with [per-channel wake masks](docs/architecture.md#shared-and-interface-clock-gates).
The [6 × 4 layout](docs/revision6-setup.md) passes routed timing, clock
and FIFO checks at 60 MHz with a 50% duty cycle. The [power comparison](docs/revision6-active.md)
uses the layout before the output driver repair.

The revision 5 hardware combines two FIFO routes with falling-edge Ethernet
SNI transmit registers. The Rust compiler lowers behavior trees to existing
match-action instructions. For a bounded transaction, start with the
[I²C write](examples/i2c_tree.pe) and its [recovery paths](docs/behavior-trees.md).
The [6 × 4 routing results](docs/revision5-margin.md) and [8 × 4 Ethernet
results](docs/sni-gds.md) describe separate earlier builds.

## Write a protocol

The [Rust compiler](crates/compiler/src/lib.rs) translates `.pe` files to readable
assembly and passes it to the [native assembler](docs/assembly.md#rust-assembler).
Run `make` from the repository root with Rust 1.75 or later and Cargo.
It builds `target/release/pec` and writes assembly and ready-to-load binaries
for all [library examples](examples/stdlib) to `target/release/stdlib/`.
Only the binary goes on the chip. To build just the host tool, use `make toolchain`.
Try the [SPI responder](examples/spi_responder.pe) or [running sum](examples/spi_accumulator.pe).

```sh
make
target/release/pec compile examples/spi_responder.pe
target/release/pec compile examples/spi_responder.pe -o responder.asm
target/release/pec assemble responder.asm -o responder.bin
```

Use `-o responder.bin` on the compiler to write the image directly. The
responder produces the same 112 bytes as the handwritten assembly and its
[golden image](test/golden/spi_responder.bin). See the [language guide](docs/language.md) for pin assignments, timing,
conditions, loops and byte variables. The [optimizer](docs/optimization.md)
preserves pin timing while combining compatible instructions and reusing
registers. Compare row counts, SRAM allocation and clock bounds with

```sh
target/release/pec compile examples/buffer_check.pe --report
target/release/pec compile examples/buffer_check.pe --report --no-opt
```

## Verify and benchmark the toolchain

The Rust compiler and assembler run without Python. Use `make check-golden`
to rebuild the library and verify the 23 original images against the checksums in
[test/golden](test/golden). The [toolchain tests](test/README.md#rust-compiler)
also compare the bytes directly, with optimization enabled and disabled.
The RTL tests load the new binaries through the chip's host interface.
Use the project Python environment for the CLI tests, RTL and benchmarks.

```sh
make check-golden
make test-rust
make test
make benchmark-compiler
make benchmark-rust
```

## Use a standard library program

The [standard library](docs/stdlib.md) supplies UART, SPI, I²C, low-speed USB,
Ethernet and custom drivers. Each [example](examples/stdlib) builds a complete
channel image. For example, change the address or rate in the I²C writer
and compile it with the same command used for a custom protocol.

```sh
target/release/pec compile examples/stdlib/i2c_400k.pe --report -o writer.bin
target/release/pec compile examples/stdlib/usb_button.pe -o button.asm
target/release/pec compile examples/stdlib/raw_rx.pe -o receiver.bin
```

Use [inline UART and pulse operations](docs/stdlib.md#inline-operations) to
combine outputs with your own loop, conditions and timing budget.

## Simulate and debug

Run the compiled bytes in Python, inspect a command in the debugger or
open a saved waveform in a browser. Use Python 3.11 or later. The simulator
uses `pec` for `.pe` and `.asm` files. Raw `.bin` files need only Python.

```sh
python3 -m tools.simulator examples/spi_responder.pe --spi 0xA1 0x07 --html responder.html
python3 -m tools.simulator examples/spi_accumulator.pe --spi 0x81 0x7F 1 --vcd sum.vcd
python3 -m tools.simulator examples/spi_responder.pe --spi 0xA1 --debug
```

The first command should print `0xA1 -> 0xA5` and `0x07 -> 0xFF`. See
[simulation and debugging](docs/simulator.md) for breakpoints, input files,
the waveform viewer, hardware coverage and RTL comparisons.

## Revision 5 UART-to-SPI bridge

Revision 5 adds two independent FIFO routes. A channel can forward each
received byte to the other channel's transmit queue without a host transaction
or a GPIO connection. Both routes default to off. The instruction format is
unchanged. See the [200 ps fast hold results](docs/revision5-margin.md),
the [170 ps fast hold results](docs/revision5-fast.md),
the [6 × 4 enable and FIFO hold recovery](docs/revision5-recovery.md),
the [USB and Ethernet power results](docs/revision5-dynamic.md),
the [6 × 4 tile comparison](docs/revision5-tile.md),
the [8 × 4 area optimization](docs/revision5-area.md),
the [hold optimization](docs/revision5-hold.md),
the [setup optimization](docs/revision5-setup.md),
the [clock tree results](docs/revision5-clocks.md) and the stable
[Revision 4 baseline](docs/sram-banks.md).

```text
uio[0] → UART RX → RX FIFO 0 → TX FIFO 1 → SPI TX → uio[4] SCK
                                                   uio[5] MOSI
                                                   uio[7] CS (active low)
```

At 60 MHz, feed idle-high 2 Mbaud 8N1 to channel 0. Channel 1 sends one
MSB-first byte per chip select at 5 MHz in SPI mode 0. It ignores MISO.
The receiver halts on a bad stop bit. There is no UART flow control.

```sh
make toolchain
target/release/pec compile examples/bridge_uart_rx.pe -o rx.bin
target/release/pec assemble examples/bridge_spi_tx.asm -o tx.bin
make test-bridge
```

With the project selected and clocked, copy the two images and
[host.py](tools/host.py) to the board, then run the following.

```python
from host import from_board

chip = from_board(tt)
assert chip.revision() >= 5
for channel, name in enumerate(("rx.bin", "tx.bin")):
    with open(name, "rb") as f:
        chip.load(channel, f.read())
chip.set_fifo_route(0)  # RX0 to TX1, after both loads
assert chip.fifo_routes() == 1
chip.start_both()
```

Stop both channels before changing routes. See the
[routing contract](docs/architecture.md#revision-5-fifo-routing) for
ownership, backpressure and restart behavior.

## Revision 4 packet engines

Each lane can share its program SRAM with packet data. Load a program to
select raw NRZ, NRZI, Manchester or external-edge operation, or use the
framing profiles for low-speed USB and 10 Mbit/s Ethernet. The chip handles
serialization, clock recovery, stuffing and serial CRC updates. Programs
decide which packets to accept and how to respond.

```sh
target/release/pec assemble usb_button -o usb_button.bin
target/release/pec assemble sni_reply -o sni_reply.bin
target/release/pec assemble sni_match -o sni_match.bin
```

The HID example is self-contained on one lane. For the serial Ethernet
responder load `sni_reply` on lane 0 and `sni_match` on lane 1 and start
both together. See the [round-trip delay sweep](docs/sni-delay.md),
[per-pad skew tests](docs/sni-skew.md), [hold repair](docs/sni-hold.md)
and [full GDS and Ethernet verification](docs/sni-gds.md).
The earlier 8 × 4 Ethernet build passed supply connectivity checks after
SRAM stripe extension and after routing and fill. Its extracted route met
setup and hold at 60 MHz at all three corners with
45–55% duty and ±125 ps core edge jitter. Minimum hold slack is 117.2 ps.
The smallest measured PHY setup margin is 1.689 ns with a nominal 10 ns
pad and mux loop and ±2 ns independent path skew.
Use an external transceiver or PHY for board testing.
These examples target digital interfaces and require board validation.
See [packet programming and wiring](docs/packets.md) and
[revision 4 verification](docs/sram-banks.md). The [packet power study](docs/packet-power.md)
explains the register activity that motivated the four write banks.

### Earlier instruction formats

Use `transfer` for timed, edge-driven or clock-stretched transfers,
`wait_level` for consecutive synchronized samples, `pulses` for data-dependent
output widths and `capture` for autonomous input measurement. Program images
with these descriptors need engine revision 3. The loader checks the hardware
revision before clearing an existing program. Original ordinary rows and WATCH
remain supported.

Program loads and instruction fetches clock both SRAM banks on the
selected channel. A packet byte clocks only the bank that contains it.
Both banks hold a waiting row with their clocks stopped. Integrated
clock gates keep the loader, FIFO storage and inactive control registers quiet.
When both channels stop or settle into eligible waits, the shared gate
pauses the core. The host and pin synchronizers stay live, so the next
command uses the same acknowledgment timing. On an enabled core edge,
a second gate clocks the 25 interface registers only on reset, a host
request or a change in the synchronized pins.
Clock tree synthesis starts with ×2 buffers and a primary driver
resized to ×8. Each lane clocks descriptor, byte, result and symbol
registers separately. Turnaround, USB SE0 timing and the Ethernet gap
share these gates. The four CRC configuration words retain independent
write clocks. Three SRAM banks sit along the bottom edge. The fourth sits
above its lane 1 partner with its pins facing inward. The physical flow
uses extracted setup paths to size SRAM read and output drivers. A fresh
extraction identifies short register and enable paths for local buffers.
The checks retain the 200 ps fast-corner hold target and separate setup
and hold limits for both FIFO directions and the clock enables.
To save area, nearby flip-flops share the cells that tie their unused
asynchronous reset pins high. Each shared tie drives at most four pins.
The final netlist check verifies every register's reset connection.
After routing, the fill step centers a passive spacer in each recovered
gap that remains free after antenna repair and data buffering.
See the [60 MHz tile, timing and power results](docs/revision5-tile.md),
[clock buffer investigation](docs/clock-buffers.md) and
[earlier placement study](docs/placement.md).

## Try the two-channel demo

Run `make setup`, then `make check` in WSL. The test
`spi_channel_to_channel` connects corresponding pins of the two channels in
simulation. Channel 0 sends a command and clocks a response. Channel 1
matches the opcode, selects one of four table entries or the default, and
drives the reply. Command `0xA1` returns `0xA5`. No host transaction is
needed between the two bytes. The same test then loads a running-sum target
and exchanges eight commands without host intervention during the burst.

The assembler accepts a text file or a named library example. The
[SPI responder assembly](examples/spi_responder.asm) produces the same
14 rows as the frozen reference. See the [language guide](docs/assembly.md)
for writing your own programs. Run these commands from the repository root
after `make`.

```sh
target/release/pec assemble examples/spi_responder.asm
target/release/pec assemble spi_query -o query.bin
target/release/pec assemble examples/spi_responder.asm -o responder.bin
target/release/pec assemble spi_accumulator -o accumulator.bin
```

For a future board test, connect uio[0] to uio[4], [1] to [5], [2] to [6]
and [3] to [7]. These are SCK, MOSI, MISO and active-low CS. Use these
images with that wiring. Other programs could drive both ends of a wire.
Disable external drivers and configure the project clock before loading.
Copy [host.py](tools/host.py) and the two images to the board.
With the project already selected and clocked through the
[Tiny Tapeout SDK](https://tinytapeout.com/guides/get-started-demoboard/),
the MicroPython sequence is

```python
from host import from_board, FAULT

chip = from_board(tt)  # release the Pico's bidirectional pins and reset
assert chip.revision() >= 3
for channel, name in enumerate(("query.bin", "responder.bin")):
    with open(name, "rb") as f:
        chip.load(channel, f.read())
chip.start_both()
assert chip.send(0, 0xA1)
for _ in range(100):
    answer = chip.receive(0)
    if answer is not None:
        break
assert answer == 0xA5
assert not (chip.status(0) | chip.status(1)) & FAULT
chip.stop(0)
chip.stop(1)
```

## Measure a pulse on the other channel

Connect only uio[0] to uio[4] with external drivers disabled. Load
`pulse_tx` on channel 0 and `pulse_meter` on channel 1, queue 0xA5 on
channel 0 and start both together. The first transmitted bit is a one.
The meter ignores pulses shorter than three clocks and captures the first
qualifying high width. After channel 1 halts, `chip.pulse_width(1)` should
return `(42, False)`, equal to 700 ns at 60 MHz. The RX FIFO also holds
the width, low byte first. Read it before stop, start or rearm. The meter
can run on another signal while unrelated rules execute.

## Example images

All rates assume a 60 MHz input clock. P0..P3 map to uio[0..3] on channel 0
and uio[4..7] on channel 1. Each image can run on either channel.

| Image | Rows | Behavior |
| --- | ---: | --- |
| `bridge_uart_rx`, `bridge_spi_tx` | 8 RX, 4 TX | UART on lane 0 P0 to write-only SPI on lane 1 via the RX0 to TX1 route |
| `uart_tx`, `uart_rx` | 6 TX, 8 RX | 115200 baud 8N1 on P0, 521 clocks per bit. Use both channels for full duplex |
| `ps2_rx` | 16 | PS/2 device-to-host receiver. P0 clock, P1 data, both inputs |
| `usb_button` | 225 | Low-speed HID enumeration and a one-bit interrupt IN report from P3 |
| `usb_nak` | 10 | NAK valid IN tokens addressed to device 0, endpoint 0 |
| `sni_tx`, `sni_rx` | 4, 5 | Buffered transmit and checked receive using a serial Ethernet PHY |
| `sni_match`, `sni_reply` | 42, 9 | Two-channel EtherType request and response |
| `manchester_tx`, `manchester_rx` | 4, 5 | Same Ethernet framing with digital Manchester symbols |
| `ether_echo` | 51 | Swap addresses and echo valid 0x88B5 frames on one Manchester lane |
| `spi_mode0` to `spi_mode3` | 4 each | 5 MHz controller, one full-duplex byte per CS assertion |
| `spi_query` | 5 | 3 MHz mode 0 controller. The sample offset is two clocks. Allow one additional clock between bytes for descriptor issue |
| `spi_responder` | 14 | Mode 0 target. A0..A3 select 3C, A5, C3, 5A. Other commands return FF |
| `spi_accumulator` | 8 | Mode 0 target. Adds each command byte into R0 and returns the new sum modulo 256 |
| `i2c_100k`, `i2c_400k` | 16 each | Open-drain controller, single write to 7-bit address 0x50. P0 SCL and P1 SDA require pull-ups |
| `sensor`, `status_wire` | 193, 10 | Bounded ID check, bus clear and retry, optional single-wire result on channel 1 |
| `i2c_read`, `i2c_target` | 50, 66 | Register read with repeated START and four-byte writable target |
| `can_tx` | 79 | 500 kbit/s base frame, live arbitration and ACK sampling |
| `jtag_idcode` | 89 | 1 MHz TAP reset and IDCODE scan |
| `pulse_meter` | 7 | Capture a high pulse on P0, ignore pulses shorter than three clocks, return a 16-bit width low byte first |
| `pulse_tx` | 3 | Emit a byte on P0 in 75-clock periods, 21 or 42 clocks high, MSB first |

UART RX checks that the start bit is still low at its midpoint. A false
start returns to idle. A low stop bit halts the receiver without queuing
the byte.

The two I²C write examples wait through clock stretching and publish 0 for success or
1 for NACK. After STOP, the program counts consecutive high SDA samples
before the next write so the pull-up delay does not consume bus-free time.
The examples assume a single controller and omit reads, arbitration and
timeouts. Stop the channel through the host if the bus stays low.

For a bounded write, compile the [I²C behavior tree](examples/i2c_tree.pe)
with `target/release/pec compile examples/i2c_tree.pe --report -o writer.bin`.
It handles one queued byte per START, issues STOP after ACK or NACK, and
reports 2 on timeout. See [behavior trees](docs/behavior-trees.md) for
deadline timing, host results and the RTL test.

Both SPI targets monitor deselection and a 1 ms
frame deadline in parallel with their ordinary rules. They release all
four local pins on either event. The accumulator keeps its sum between
frames until stopped, restarted, cleared or reset.

Each FIFO holds eight bytes. Check `chip.queue_levels(channel)` for TX and
RX occupancy. A push beyond capacity faults the channel and releases its
pins. Host software and external wiring can limit sustained throughput.
The board adapter has not been exercised on fabricated hardware.

## Receive PS/2 frames

Run `target/release/pec assemble ps2_rx -o ps2_rx.bin` and load the image
on either channel. Connect the device clock to P0 and data to P1. Use
pull-ups and a level shifter for signals above the board's 3.3 V I/O level.
Start the channel and read raw bytes with `chip.receive(channel)`.

The program samples eight data bits LSB first on falling clock edges.
Two branches track even and odd parity. Only frames with odd parity and
a high stop bit reach the RX FIFO. A 65,535-clock deadline (about 1.09 ms
at 60 MHz) returns the receiver to idle after an incomplete frame.
The receiver leaves the bus released. Device commands and scan-code
decoding are outside this example.

## Build settings

| Setting | Value |
| --- | --- |
| Shuttle workflow | `ttihp27a` |
| Process | IHP 130 nm, `ihp-sg13cmos5l` |
| Allocation | 6 × 4 tiles (1,289.28 × 710.64 µm) |
| Top module | `tt_um_varrahan_protocol_emulator` |
| Target clock | 60 MHz (16.666 ns timing constraint) |
| Interface | 8 inputs, 8 outputs, 8 bidirectional pins, `clk`, `rst_n`, `ena` |

## Local development in WSL

Run commands from the repository root on the Linux filesystem in Ubuntu 24.04
(x86-64). The local flow runs directly in WSL with no Docker daemon.
Use Git, Make, Rust 1.75 or later, Cargo, Python 3.12, [uv](https://docs.astral.sh/uv/), Icarus Verilog,
Verilator and the Cairo runtime. For physical builds also install curl,
`bubblewrap` and `squashfs-tools`.

```sh
make setup          # First run or after dependency changes
make check          # Validate config, lint, compare binaries and run the tool and RTL tests
```

For the full flow, allow about 10 GB of free space for the tools and physical build.

```sh
make setup-asic     # Includes make setup, precheck tools, PDK and LibreLane
make verify         # Run checks, harden, run precheck and simulate the gate netlist
make power          # Profile 20 gate-level workloads at all three corners
```

The setup is project-local. [setup.sh](scripts/setup.sh) pins the support tools,
PDK and the checksum of the [LibreLane release](https://github.com/librelane/librelane/releases/tag/3.1.0rc1).
[eda.sh](scripts/eda.sh) uses a temporary Linux mount namespace to make the
package's bundled tools available under `/nix` only for the command. This
requires unprivileged user namespaces. No global Nix installation is needed.
When updating the flow, compare the versions with the
[shuttle action](https://github.com/TinyTapeout/tt-gds-action/blob/ttihp27a/action.yml).

| Command | Output |
| --- | --- |
| `make config` | Generated `src/user_config.json` and `src/config_merged.json` |
| `make test` | RTL results in `test/results.xml` and waveform in `test/tb.fst` |
| `make test-bridge` | FIFO routing tests and four UART rates in `test/output/bridge.xml` |
| `make test-packet-gates` | Yosys proof of packet write enables and the receive phase invariant |
| `make test-formal` | SAT checks of queue order, deadline handling, wake masks, routing and packet validation with six negative controls |
| `make test-sleep` | Full RTL regression against an always-clocked reference for the shared gate |
| `make test-archive ARCHIVE=path/to/evidence.zip` | Compare RTL hashes and exercise the saved functional gate netlist |
| `make test-route-plan` | Check the [six detailed routing passes](docs/revision6-setup.md#reproduce) with the installed LibreLane tools |
| `make harden` | LibreLane reports in `runs/wokwi/` and local artifacts in `tt_submission/` |
| `make check-layout RUN=runs/wokwi` | Check physical reports, replay setup by clock edge and verify hold, clock enables and FIFO margins |
| `make setup-report` | [Extracted setup by clock edge](docs/revision6-setup.md), including both launches at shared Ethernet outputs |
| `make hold-report` | [Trace hold repairs](docs/hold-repair.md) to the tightest path through each delay cell in `test/output/holds/hold_cells.csv` |
| `make precheck` | Checks the existing GDS and writes `tt/precheck/reports/results.md` |
| `make test-gl` | Repeats the tests with the existing IHP gate netlist and cell models |
| `make power` | Stock OpenSTA estimates from clean VCDs for 20 workloads at three corners in `test/output/power/power.csv` |
| `make power-audit CONTROL=path/to/old/run` | [Paired SRAM power audit](docs/sram-power-audit.md) using both routed netlists and measured accesses |

The [Revision 6 timing audit](docs/revision6-setup.md) shows how the
checker applies the historical full-cycle floors to same-edge paths
and the initial Revision 6 floors to opposite-edge Ethernet paths.
Shared pins must pass both. Hold and FIFO requirements are unchanged.
Rebuild after changing the design before running the last two commands.
The build records the current Git HEAD. Use a clean committed revision for
a submission build. Local commands do not publish or submit the project.
The [workflows](.github/workflows) run on GitHub after a push.

### Clean local outputs

Run cleanup on its own from the repository root in Ubuntu or WSL.

```sh
make clean DRY_RUN=1                # Preview without deleting files
make clean                          # Remove temporary files and reports older than 7 days
make clean CLEAN_DAYS=30 DRY_RUN=1  # Preview with longer report retention
```

Cleanup removes Python and pytest caches, Cargo debug and temporary outputs,
`test/sim_build`, the copied gate netlist, FIFO simulation binary, test results
and testbench waveforms. The age limit applies to loose logs, XML results,
waveforms and simulation binaries in `test/output` and to the default benchmark,
hold, power, SRAM audit and SNI core timing reports. A recent file or an
unrecognized file type keeps the entire report directory. Use `CLEAN_DAYS=0`
to include fresh reports.

The [cleanup script](scripts/clean.py) leaves `test/golden`, `target/release`,
installed tools, virtual environments, the PDK, generated design configurations,
`runs`, `tt_submission` and custom study folders in place. It skips tracked
paths and symlinks. Cleanup stops if it detects a running build or an open
output. New Make invocations wait for cleanup using `flock`. For jobs started
outside Make, detection depends on processes visible in Linux `/proc`.

## Credits and disclosure

This project started from the [Tiny Tapeout IHP template](https://github.com/TinyTapeout/ttihp-verilog-template/tree/3b87b05b738e62103995470f655c4d218d6407fb).
The SRAM integration, simulation models and physical verification choices are
described in [Physical design](docs/physical.md). The design concept came
from the project author. OpenAI Codex assisted with the architecture, RTL,
programming tools, example programs, testbench, physical integration and
documentation. See the [competition FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq).
