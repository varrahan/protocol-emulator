# Simulation and debugging

The [Python model](../tools/simulator.py) executes the same big-endian
64-bit instructions as a hardware channel. A run starts immediately after
START with row 0 ready. The compiler and assembler supply labels and source
lines for debugging. Raw images run without either source file.

Use Python 3.11 or later from the repository root. Run `make toolchain` before
simulating `.pe` or `.asm` files. The debugger calls `target/release/pec`
with `--debug-info` to obtain the words and source mapping in one pass.
A raw `.bin` needs only Python. No HDL tools, browser extensions or server
are needed to simulate a program or inspect the result.

## Replay SPI frames

```sh
python3 -m tools.simulator examples/spi_responder.pe --spi 0xA1 0xA3 0x07 --html responder.html --vcd responder.vcd
python3 -m tools.simulator examples/spi_accumulator.pe --spi 0x81 0x7f 1 0xff 42 3 0xe5 9 --html accumulator.html
```

The first command reads back A5, 5A and FF. The second reads back 81, 00,
01, 00, 2A, 2D, 12 and 1B in hex. The sum persists between chip selections.

`--spi` schedules physical input levels for a mode 0 controller. It holds
CS low across eight command bits and eight reply bits, MSB first. The harness
samples the driven MISO line just before each reply rising edge. An undriven
bit produces an `undriven` reply. The default half period is six project
clocks. Change it with `--half N`. A protocol source supplies SCK, MOSI, MISO
and CS pin assignments. Assembly and raw images use P0, P1, P2 and P3 in
that order. The trace frequency comes from the protocol or defaults to
60 MHz. `--hz` changes the display and VCD time scale.

## Interactive debugger

```sh
python3 -m tools.simulator examples/spi_responder.pe --spi 0xA1 --debug
```

Try this sequence with the example. The first stop is the receive descriptor.
The next command finishes the byte, leaving A1 in RX. One more clock dispatches
to the row that loads A5. The watch stops when the target enables MISO.

```text
break 3
continue
next
step
watch oe
continue
state
quit
```

| Command | Action |
| --- | --- |
| `list`, `state` | Show the instruction list or the next row, register values, pins, deadline and queues |
| `step [N]`, `s` | Advance one or N clocks |
| `next`, `n` | Finish the current instruction, including a parked descriptor or wait, or stop on interruption |
| `break 3`, `break release`, `break :14` | Toggle a breakpoint at a decimal row, label or first row for a source line. Hex addresses such as `0x0c` also work |
| `continue`, `c` | Run to the next breakpoint, watch change, channel stop or clock limit |
| `watch sum`, `watch R0`, `watch cause` | Toggle a change watch. A variable name watches its physical register, which may be reused |
| `pins 0x8`, `pins auto` | Override scheduled raw inputs or return to the schedule at the current clock |
| `send 0xA5`, `receive` | Enqueue one TX byte or consume one RX byte between clocks |
| `memory 2040 8` | Inspect an SRAM byte range |
| `reset`, `quit` | Replay from the initial inputs and queues, or exit and save any requested trace files |

Breakpoints stop before executing the destination. A parked row does not
retrigger the breakpoint on each clock. `step` and `next` ignore breakpoints
but honor watches. The debugger shows the next PC in decimal. Its pin value
is the synchronized sample available to the next row. Use `--cycles N` to
bound a run. The default is the stimulus length or 1,000 clocks without a
schedule. A deadline or runaway wait cannot block the debugger indefinitely.

## Inspect waveforms

Open the generated HTML file directly in a browser. Select an SPI frame to
focus on the command and reply. Click or drag on the waveform to move the
cursor. Use the arrows for one clock, **Next row** or **N** for the next
instruction, **Play** to replay and **Fit** to see the entire run. The slider
moves through the trace even while zoomed in. Select an executed instruction
to find its next occurrence. Gray disabled instructions did not execute.

Each column represents one clock. PC is the executed row in hex. The source
pane shows its successor and outcome. The registers, drive mask and output
enables reflect the result of that edge. The input fields distinguish raw
pins from the two-clock-delayed sample evaluated by the row. A dashed Z
segment on MISO means the target released the pin. For other pins the viewer
shows the output when driven and the supplied input otherwise.

Use `--vcd trace.vcd` for GTKWave or another VCD reader. The file includes
the raw and synchronized inputs, execution and successor PCs, all four
registers, FIFO levels, shifters, control state and P0..P3 output drivers
with explicit high impedance. Timestamps are rounded independently to 1 ps.

## Other inputs

Use `--pins 0x8` for an initial and idle input nibble. A stimulus file
contains one run per line with a positive clock count, a P3..P0 bit mask
and an optional peer marker. Each run supplies new raw levels. The two
synchronizer stages start at the initial mask. The peer marker is sampled
directly. Supply up to eight initial TX bytes using `--tx`.

```text
# clocks  pins  peer
12        0x8   0
10        0x0   1
6         0x2
6         0x3
12        0x8
```

```sh
python3 -m tools.simulator examples/spi_responder.asm --pins 8 --stimulus pins.txt --html abort.html
python3 -m tools.simulator examples/buffer_check.pe --cycles 123 --html buffer.html
```

For custom wiring, run `make` to build the images and step the model directly. Sample both sides' previous
outputs before stepping either channel.

```python
from pathlib import Path
from tools.simulator import Simulator

images = Path("target/release/stdlib")
sender = Simulator((images / "pulse_tx.bin").read_bytes(), tx=[0xA5])
meter = Simulator((images / "pulse_meter.bin").read_bytes())
for _ in range(100):
    wire = sender.drive & sender.oe & 1
    sender.step()
    sample = meter.step(wire)
    if sample.done or sample.fault:
        break
assert meter.receive() == 42
```

## Model scope

The simulator implements the operations emitted by the [protocol compiler](language.md),
ordinary rules and parallel actions, WATCH, timed and external transfers,
clock stretching, pulse trains, level waits, pulse capture, byte SRAM access
and fixed-length FIFO copies. The input API accepts already resolved digital
levels. It does not simulate electrical contention or the nibble host bus.
Host FIFO operations happen between clocks. Unwritten SRAM initially reads
as zero in the model. Hardware programs must initialize their data.

Use the RTL suite for packet wire traffic, metadata and dynamic-length
drains. The model rejects those instructions explicitly. Link and CRC setup
consume instruction time but do not start a USB or Ethernet wire model.

## RTL comparison

Run `make test COCOTB_TEST_FILTER=simulator_` in the project's WSL environment
or run the full `make test` suite. The [comparison](../test/simulator_checks.py)
loads the Rust-compiled responder and accumulator into separate RTL lanes.
The two Python simulators independently load the [golden images](../test/golden).
The test applies identical pin levels and checks 17 state values per lane
after each clock, including both shifters, PC, busy, all four byte registers,
deadline, event cause, pin drives and output enables. It also checks wire
replies against the expected lookup table and modulo-256 sum.

Each lane sees 115,508 clocks, including an aborted partial command, a real
60,000-clock timeout, eight burst commands and all 256 command bytes. A
second comparison exercises delayed sampling, clock stretching, pulse
measurement, pulse generation, qualified level waits and SRAM access.
The [I²C tree](behavior-trees.md) comparison resolves an open-drain bus,
checks the bits and host result independently, and compares the model and
RTL execution state after each edge.
These checks use internal signals available in RTL simulation.
