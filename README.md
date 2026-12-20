# Protocol Emulator

Two programmable serial interfaces for the
[Jane Street × Tiny Tapeout challenge](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/).
Each channel can run a match-action rule per clock or hold a transfer descriptor in its private
256 × 64 SRAM. Each also has four byte registers, an ALU, eight-byte TX
and RX FIFOs, parallel pin and timeout guards, autonomous shifting and an independent pulse-width counter. Load a new image to
change timing, pin roles or message handling. The chip starts empty after reset.

[Datasheet](docs/info.md) · [Architecture and rule format](docs/architecture.md) ·
[Programs](examples/programs.py) · [Tests](test/README.md) · [Physical design](docs/physical.md)

## Revision 3

Use `Program.transfer` for timed, edge-driven or clock-stretched transfers,
`wait_level` for consecutive synchronized samples, `pulses` for data-dependent
output widths and `capture` for autonomous input measurement. Program images
with these descriptors need engine revision 3. The loader checks the hardware
revision before clearing an existing program. Original ordinary rows and WATCH
remain supported.

The SRAM holds a waiting row with both read and memory enables low. Integrated
clock gates keep the loader, FIFO storage and inactive control registers quiet.
The chip uses the Tiny Tapeout power rails throughout. See the [clock and
power results](docs/physical.md) for coverage and limitations.

## Try the two-channel demo

Run `make setup`, then `make check` in WSL. The test
`spi_channel_to_channel` connects corresponding pins of the two channels in
simulation. Channel 0 sends a command and clocks a response. Channel 1
matches the opcode, selects one of four table entries or the default, and
drives the reply. Command `0xA1` returns `0xA5`. No host transaction is
needed between the two bytes. The same test then loads a running-sum target
and exchanges eight commands without host intervention during the burst.

To inspect the assembled table or produce raw images, run these commands
from the repository root with Python 3.

```sh
python3 -m tools.assembler spi_responder
python3 -m tools.assembler spi_query -o query.bin
python3 -m tools.assembler spi_responder -o responder.bin
python3 -m tools.assembler spi_accumulator -o accumulator.bin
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
assert chip.revision() == 3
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
| `uart_tx`, `uart_rx` | 6 TX, 8 RX | 115200 baud 8N1 on P0, 521 clocks per bit. Use both channels for full duplex |
| `ps2_rx` | 16 | PS/2 device-to-host receiver. P0 clock, P1 data, both inputs |
| `spi_mode0` to `spi_mode3` | 4 each | 5 MHz controller, one full-duplex byte per CS assertion |
| `spi_query` | 5 | 3 MHz mode 0 controller. The sample offset is two clocks. Allow one additional clock between bytes for descriptor issue |
| `spi_responder` | 14 | Mode 0 target. A0..A3 select 3C, A5, C3, 5A. Other commands return FF |
| `spi_accumulator` | 8 | Mode 0 target. Adds each command byte into R0 and returns the new sum modulo 256 |
| `i2c_100k`, `i2c_400k` | 16 each | Open-drain controller, single write to 7-bit address 0x50. P0 SCL and P1 SDA require pull-ups |
| `pulse_meter` | 7 | Capture a high pulse on P0, ignore pulses shorter than three clocks, return a 16-bit width low byte first |
| `pulse_tx` | 3 | Emit a byte on P0 in 75-clock periods, 21 or 42 clocks high, MSB first |

UART RX checks that the start bit is still low at its midpoint. A false
start returns to idle. A low stop bit halts the receiver without queuing
the byte.

The I²C examples wait through clock stretching and publish 0 for success or
1 for NACK. After STOP, the program counts consecutive high SDA samples
before the next write so the pull-up delay does not consume bus-free time.
The examples assume a single controller and omit reads, arbitration and
timeouts. Stop the channel through the host if the bus stays low.

Both SPI targets monitor deselection and a 1 ms
frame deadline in parallel with their ordinary rules. They release all
four local pins on either event. The accumulator keeps its sum between
frames until stopped, restarted, cleared or reset.

Each FIFO holds eight bytes. Check `chip.queue_levels(channel)` for TX and
RX occupancy. A push beyond capacity faults the channel and releases its
pins. Host software and external wiring can limit sustained throughput.
The board adapter has not been exercised on fabricated hardware.

## Receive PS/2 frames

Run `python3 -m tools.assembler ps2_rx -o ps2_rx.bin` and load the image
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
| Allocation | 8 × 4 tiles |
| Top module | `tt_um_varrahan_protocol_emulator` |
| Target clock | 60 MHz (16.666 ns timing constraint) |
| Interface | 8 inputs, 8 outputs, 8 bidirectional pins, `clk`, `rst_n`, `ena` |

## Local development in WSL

Run commands from the repository root on the Linux filesystem in Ubuntu 24.04
(x86-64). The local flow runs directly in WSL with no Docker daemon.
Use Git, Make, Python 3.12, [uv](https://docs.astral.sh/uv/), Icarus Verilog,
Verilator and the Cairo runtime. For physical builds also install curl,
`bubblewrap` and `squashfs-tools`.

```sh
make setup          # First run or after dependency changes
make check          # Validate docs and ports, generate config, lint and run RTL tests
```

For the full flow, allow about 10 GB of free space for the tools and physical build.

```sh
make setup-asic     # Includes make setup, precheck tools, PDK and LibreLane
make verify         # Run checks, harden, run precheck and simulate the gate netlist
make power          # Profile five matched gate-level workloads after hardening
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
| `make harden` | LibreLane reports in `runs/wokwi/` and local artifacts in `tt_submission/` |
| `make precheck` | Checks the existing GDS and writes `tt/precheck/reports/results.md` |
| `make test-gl` | Repeats the tests with the existing IHP gate netlist and cell models |

Rebuild after changing the design before running the last two commands.
The build records the current Git HEAD. Use a clean committed revision for
a submission build. Local commands do not publish or submit the project.
The [workflows](.github/workflows) run on GitHub after a push.

## Credits and disclosure

This project started from the [Tiny Tapeout IHP template](https://github.com/TinyTapeout/ttihp-verilog-template/tree/3b87b05b738e62103995470f655c4d218d6407fb).
The SRAM integration, simulation models and physical verification choices are
described in [Physical design](docs/physical.md). The design concept came
from the project author. OpenAI Codex assisted with the architecture, RTL,
programming tools, example programs, testbench, physical integration and
documentation. See the [competition FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq).
