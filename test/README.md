# Verification

In Ubuntu or WSL, install Rust 1.75 or later and Cargo, then run `make setup`
and `make check` from the repository root. Plain `make` builds `pec` and
the library programs. Use `make test-rust test` for the binary comparisons
and RTL simulations without the physical design checks.

The [sensor and peripheral checks](peripheral_checks.py) run on RTL and
functional gates. The [verification notes](../docs/peripherals.md#verification-boundaries)
explain the SAT properties, mutation tests and forced-open clock comparison.
Run `make lab-capture` separately to regenerate the [trace lab](../docs/lab.md).
Its [recording bench](lab_checks.py) uses the hardware PCs for display
and checks the results against independent pin-level expectations.

The [tool tests](test_tools.py) check image encoding, branch and dispatch
bounds, input validation, timeouts and rejection. The [assembly tests](test_assembly.py)
compare the SPI responder with its golden image,
check other example images and exercise source diagnostics. The
[compiler tests](test_compiler.py) reassemble the generated SPI source, compare
the result with its golden image and cover timing, branches, register
operations and diagnostics. The [optimizer tests](test_optimizer.py) compare
optimized and original schedules, check register conflicts at guard exits,
and exercise SRAM and timing limits. [cocotb](test.py) drives only
the top-level pins at 16,666 ps per clock. It uses the IHP functional SRAM model
in both RTL and gate simulations. The [clock trim tests](test_clock_trim.py)
exercise the balancing chain selection, protected leaves, fanout limit and
rejection of unintended clock changes.

The [standard library tests](test_stdlib.py) check all 23 named
[protocol sources](../examples/stdlib) and two additional raw packet examples.
The raw examples use separately written assembly as references.
The serial and packet RTL tests load the fresh `target/release/stdlib/*.bin`
files through the host. Each named image must equal its [golden file](golden)
before loading. The log identifies the file and channel after the loader's
last-row readback succeeds. `make rtl-programs` also builds the handwritten
protocols and [test fixtures](programs) under `target/release/rtl/`.

The [simulator tests](test_simulator.py) cover binary execution, the debugger,
input plans, VCD and HTML export. The RTL-only [differential tests](simulator_checks.py)
compare Rust-built binaries in the RTL against the frozen images in
the Python model. Run `make test COCOTB_TEST_FILTER=simulator_` to focus
on the simulator comparisons. See [the test procedure](../docs/simulator.md#rtl-comparison).

| Test | Observations |
| --- | --- |
| Revision 6 wake masks | Exercise all 16 values on both lanes, writes while running, CLEAR, STOP, reset, stale history, one-cycle pulses, previous-sample matches and WATCH aborts |
| SPI simulator comparison | Compare both target engines after every clock across a partial command, full timeout, eight-command burst and all 256 command values |
| Transfer simulator comparison | Compare timed sampling, clock stretching, pulse generation, pulse measurement, level wait, SRAM writes and reads, FIFO delivery and halt |
| I²C tree simulator comparison | Check open-drain bits, STOP, both NACKs, bounded stretches, four stuck-clock cases and queued writes against the model on every clock |
| Stopped wake-up | Toggle pins and inactive payload bits, check live debug, ACK timing and the first edge after single and simultaneous starts. Deselect and retry an invalid START |
| Capture reset | Read all four width nibbles on each channel immediately after power-up reset and require zero before any program is loaded |
| Host driver | Load the actual SPI image through the blocking Python driver, tie MOSI to MISO in the testbench, queue a byte and read it back |
| Full table | Load 256 rows, reject an extra nibble, jump to the last address and check the outputs |
| Loader and faults | Reject partial starts, malformed transfers and live edits. Release outputs on halt, invalid jumps, FIFO errors or deselection |
| Parallel events | Assert the main predicate, pin abort and timeout on the same edge. Check priority, output release, cause and cancellation of the push |
| Guard across branches | Count down across alternating rows, override an empty pull and fault on a bad handler address |
| Concurrent FIFO read and write | Pop on the exact edge of a push when occupancy is one or eight |
| TX FIFO refill | Commit a new host byte on the same clock as a pull from one-entry and seven-entry queues, then check every transmitted bit |
| RX backpressure | Wait for space in a full queue, refill after a pop, preserve data across stop and flush both queues on clear |
| Stateful actions | Write all four registers on the final bit, restore each, test wrapping addition, XOR and both outcomes of compare in both lanes |
| Streaming FIFOs | Preload eight TX bytes, reject the ninth and exchange 64 bytes per lane at precisely 104 clocks per byte |
| Paired channels | Check the exact cycle trace of counter, simultaneous start, marker propagation and halt |
| Randomized parallel actions | Compare every drive bit and enable against a seeded bit-list model over 128 rows, including shifts, copy, load, waits and release |
| UART | Send 8N1 at 521 clocks per bit while receiving at 520 clocks per bit, then clear one channel independently |
| Inline library operations | Compare every driven clock of a 169-clock UART and pulse loop over two iterations |
| Library USB NAK | Reject corrupt, misaddressed and non-IN tokens and check the EP0 handshake |
| Library packet streams | Check the SNI transmit frame, then transmit and receive Manchester Ethernet and stuffed NRZI frames with independent encoders |
| UART start validation | Reject low pulses of 1, 3, 180 and 259 clocks. Receive back-to-back bytes at four bit periods and halt on a low stop bit |
| PS/2 receiver | Send frames at 15 kHz. Recover from a stalled frame, reject parity and stop errors, and verify the raw bytes from valid frames |
| SPI controller | Check both clock polarities and phases, full duplex data, CS and edge spacing |
| SPI channel to channel | Wire the channels together, exchange queries, run an eight-byte burst with the library [accumulator](../examples/stdlib/spi_accumulator.pe) and check for contention |
| SPI responder | Load the compiled [responder](../examples/spi_responder.pe), abort an incomplete frame, exercise all four dispatch entries and two default commands, then check for high impedance |
| Compiler buffer check | Run the [buffer example](../examples/buffer_check.pe) on both lanes with and without optimization. Compare every driven bit and enable and check the predicted 41-clock period |
| I²C | Resolve the open-drain bus with a target, test both rates, clock stretching, ACK and address/data NACK |
| I²C bus-free time | Queue writes and measure STOP to the next START with immediate and delayed pull-ups. Require at least 78 clocks at 400 kHz and 282 at 100 kHz |
| Transfer boundaries | Check every word length, both bit orders, all four phases/polarities, unequal durations and 1/4,096-clock limits |
| Conditional timing | Reject a level that deasserts early and check delayed capture without moving the clock |
| Pulse train and meter | Feed one channel's data-dependent pulses into the other and verify width and sticky readback |
| Pulse filtering | Check a low-going pulse, minimum-width filtering, 16-bit saturation, overflow and capture during unrelated rows |
| Cancellation and errors | Stop during a burst, abort on pin or final deadline, and fault on malformed pin assignments or premature capture reads |
| External clock | Vary edge spacing while shifting in both directions and releasing the TX pin on completion |
| Predicate wake-up | After 1,024 clocks, use a one-clock pin pulse to trigger a compare. Check the next branch, timing, TX arrival, stop, restart and deselection |
| Timed interrupt | Interrupt a long wait, measure the next delay, branch on a miss and verify writes on every matched self-loop |

## Rust compiler

`make check-golden` checks the SHA-256 manifest against both the 23 frozen
binaries and the default build. Both `make test-rust` and `make test-tools`
include `make test-pec` for the [compiler](test_compiler.py) and
[assembler](test_assembly.py) CLI checks. Run `make test-rust test-tools`
to run the shared tests once. The [Rust regression](../crates/compiler/tests/golden.rs)
compiles every named source with optimization enabled and disabled, reassembles
the generated text and compares all resulting bytes to the same golden file.
Run it independently with `cargo test --locked --workspace`.

## Rust assembler

The [assembler tests](test_assembly.py) compare file and named assembly with
the golden bytes. They also cover listing output, a seeded 256-row table,
packet and transfer boundaries, diagnostics and output preservation.
The RTL bench passes its custom assembly fixtures to `pec` and injects
deliberately malformed images directly for hardware fault checks.

## Benchmarks

Run `make benchmark-rust` for assembly and `make benchmark-compiler` for
end-to-end compilation. Both use the same 23 programs. The compiler benchmark
also measures the handwritten buffer check and both SPI targets with and
without optimization. The [harness](../tools/benchmark_assembler.py) writes
`benchmark.csv` and `samples.json` to `test/output/benchmark-assembler/` or
`test/output/benchmark-compiler/`.

Library timing includes parsing, validation and serialization of preloaded
sources. CLI timing launches a new process for each file and includes file
I/O. Both report medians of nine samples after warmup. The harness checks
the named images against the golden files outside the timed region.

## RTL activity and physical checks

The seven RTL-only [activity tests](power_checks.py) count gated clock
edges. The shared gate stays closed for 96 cycles of input noise, pulses
once per stopped command (including rejection), pulses twice in a
64-cycle TX wait, closes after STOP and reopens on reset. The mask sweep
counts both transitions of each of eight inputs for every extra mask on
each lane. It also checks rejection of unrelated UART noise. The interface
gate test covers a stopped input change, a one-cycle pulse, back-to-back
changes, idle waits, host replies and reset. The first RTL and gate test
also checks both packet engines for a known idle state before any SRAM read.

The [standalone FIFO sweep](fifo_tb.v) runs with `make test-fifo` and
as part of `make check`. It reaches each read position and occupancy, then
exercises every legal combination of push and pop. It compares the queue
with a list model, checks storage pulses and drains every result in order.
The sweep covers 264 cases in 6,400 cycles.

The cocotb FIFO test watches the storage clocks of all four queues.
Two full batches of distinct bytes wrap the pointer and exercise every
byte, including boundaries in the optional split arrays. SPI loopback checks the bytes in order while the test also
checks that inactive bytes keep their contents. The first byte goes
directly to the front register. Clear leaves the backing clocks quiet.

The physical tests in [test_hold_eco.py](test_hold_eco.py) exercise
the data-net filters and slack calculation. They check for changed
primary-clock loads, geometry, routing rules, via types and patch offsets.

The channel tests check ring writes,
clocked loader cycles, 128 stopped clocks and a 64-clock empty TX wait.
Status reads leave the stopped execution bank idle. Each host TX nibble
clocks that bank once and leaves its timing counters idle.
After the initial setup, each SPI byte takes 104 system clocks, 19 execution
clocks, 103 timing clocks and three SRAM reads. The testbench starts the
clock low to latch reset before the first rising edge. [clock_gate.v](clock_gate.v)
is a low-phase latch model for RTL simulation. The routed netlist uses the
IHP library cells. Both flows run the same functional cases from
[test.py](test.py), [packet_checks.py](packet_checks.py) and
[route_checks.py](route_checks.py).
[field_checks.py](field_checks.py) monitors all eight packet configuration
clocks and their data in both flows. It checks the four independent writes,
a timeout during decode, lane isolation and clearing the configuration.

The second test in [field_checks.py](field_checks.py) counts setup,
byte, result and symbol clocks on both channels during each packet
workload. It checks the turnaround and gap counts and waits another 100
cycles to catch stray clocks. With the ASIC tools installed,
`make test-packet-gates` runs [Yosys SAT](packet_gates.ys) on the RTL.
It proves the legal receive phases are invariant and that every changed
word in the four banks has its enable asserted. The 40 assertions include
reset, cancellation, edge-driven operation and the three moved counters.

`make check-layout` reconstructs each permitted clock bypass and drive change
from the routed netlists. It checks the ×8 primary driver and the planned
×1, ×2, ×4 and ×8 buffers against the physical layout. It verifies a dedicated gate
on each of the four SRAM banks and requires 40 gates with single-gate FIFO
storage. It traces all 256 FIFO backing bits,
256 CRC configuration bits and 696 other packet registers to the
intended clock source. It checks every enable for setup and hold, along
with minimum clock pulse width and period.

The [setup tests](test_hold_eco.py) check the thresholds for stronger
SRAM read drivers and output repeaters. The flow screens every SRAM
output bit and checks the heaviest typical output-enable and data paths.
Eligible ×1 fanout repeaters on those outputs need at least 52 fF of load.
The routed audit checks that each isolated enable or antenna branch
retains its original driver and loads. The [clock tree tests](test_clock_trim.py)
cover the two-row floorplan and reject taps inside the serial runs.
The following placement-specific passes describe the earlier revision 5
route. The [combined flow](../docs/physical.md) uses fresh timing reports
for the margin pass and omits the fixed clock groups and site assignments.

After the first clock route, the [clock planner](../scripts/clock_groups.py)
keeps each packet load under its original gate and combines pairs of
four-flop synchronizer branches. The audit compares the complete final
clock graph with the plan, including each clock source and drive size.

After clock regrouping, the [hold repair](../scripts/hold_recovery.py)
resizes two interface enable drivers and adds a local data buffer in
each FIFO direction. The layout audit checks the signal connections
and nine protected clock routes. The [fast hold pass](../scripts/fast_hold.py)
then adds 17 private buffers and strengthens two signal drivers. Only
one synchronizer leaf may reroute. The audit checks the resulting clock
geometry, buffer connections and passive spacer placement.

The [margin pass](../scripts/margin_hold.py) extracts the routed design
again. It checks 1,937 register data pins and 40 clock enables, then
buffers private inputs with fast hold below 200 ps. The planner preserves
existing delay chains and avoids clock tracks at buffer pins.
The [balance pass](../scripts/balance_hold.py) strengthens seven drivers,
buffers five more paths and removes one single-load clock buffer per lane 1
SRAM bank. The audit checks the exact netlist edits and compares the other
858 clock routes with the layout before balancing.

The [layout checks](../scripts/check_layout.py) require at least 200 ps
of fast hold slack. The extracted [clock checks](../scripts/check_clocks.py)
enforce the prior setup and hold minima for 40 enables and 72 FIFO
capture pins per direction at each corner. Each FIFO report restricts
launches to the other channel's eight RX front registers.
See the [200 ps comparison](../docs/revision5-margin.md),
the [170 ps comparison](../docs/revision5-fast.md),
the [hold recovery results](../docs/revision5-recovery.md),
the [dynamic power comparison](../docs/revision5-dynamic.md) and
the [6 × 4 floorplan](../docs/revision5-tile.md).

The [reset tie planner](../scripts/tie_groups.py) considers only private
high ties on inactive register resets. Each retained driver serves at most
four registers whose placement origins are within 18 µm Manhattan distance
of its origin. The tests cover the distance boundary, the fanout limit and
incorrect polarity or connectivity. `make check-layout` reconstructs the
groups from the first routed DEF and checks all tie-high drivers and
register reset pins against the final netlist.

After routing, [local fill](../scripts/local_fill.tcl) places a two-site
passive spacer at the center of each four-site gap left by a removed tie
unless an antenna diode occupies a center site.
The standard fill pass handles the other sites. The checker compares
spacer coordinates and orientations with the first DEF and checks the
final layout for overlaps.

For hold pruning the checker compares the primary clock route, the
removed and added cell names and the destination list against the
selection report. It requires disjoint downstream pins and at least
110 ps in the individual and combined data screens. Direct register
loads also need 10 ps of headroom. A separate preview uses the intended
SRAM data driver sizes, clock sizes and bypasses. It requires 170 ps, including alternate
paths to the same register.

The flow repeats the clock preview with only the selected removals
applied. If either clock model gives less than 90 ps of hold, the
input needs a long delay cell and at least 2.65 ns of projected setup.
For each projected hold threshold crossed below −75, −260 and −460 ps,
the flow adds one more long delay and requires 0.75 ns of additional setup.
Other register inputs below 170 ps and SRAM inputs below 210 ps in the
updated preview need a smaller cell and 2.25 ns of projected setup.
The flow isolates just the selected sink on a shared net. The checker
uses `padding.csv` to trace each chain from the destination in the
final DEF and verify its length and cell types.

For final signoff the checker reads the new extraction without
screening overrides. It requires at least
110 ps on every timed destination downstream of a removal, including
alternate fanout paths. The whole-chip test uses the original SDC.

The watchdog tests replace a 16-clock deadline with a one-clock deadline
and check that the interrupt fires before the original deadline. They also
disarm a live count and cancel a pulse while preserving a completed capture
on the other lane. The RTL pulse counters require exactly 1,024 watchdog
edges for a 1,024-clock wait. The execution and context banks wake on
the final edge. A pin-only abort consumes no watchdog pulses.

### Revision 5 FIFO routes

[route_checks.py](route_checks.py) drives only top-level ports. The standard
suite includes the 2 Mbaud case. Run `make test-bridge` from the repository
root to repeat it at 1 Mbaud, 500 kbaud and 250 kbaud as well. The sweep
writes `test/output/bridge.xml`. The lower rates use the same UART receiver
builder with a different bit period.

* The blocking host driver loads the UART and SPI programs, routes RX0 to
  TX1 and starts both channels. Each rate sends all 256 byte values in a
  permuted sequence, with consecutive 8N1 frames at exact integer periods
  and no host traffic. The monitor checks GPIO direction, active-low CS,
  eight mode 0 clocks per byte, six core clocks per half-cycle, data order
  and empty queues at the end. No external loopback connects the lanes.
* The I²C tree test holds SCL low through the first deadline, routes the
  result when lane 0 halts and decodes the timeout byte on lane 1 SPI.
* The ownership test covers a staged low TX nibble, access to reserved and
  unreserved endpoints, live configuration rejection, a STOP edge with
  data pending, and recovery through disable, CLEAR and deselection.
* Reverse routing fills TX0 and RX1, stalls a packet drain and checks the
  original TX prefix followed by every routed byte after the sink resumes.
* With a stalled sink, an unconditional producer faults on its seventeenth
  push. The host and the peer recover the eight bytes in each queue.
* Concurrent packet drains and fills check both routes with different
  payloads. Reset must restore host ownership.

### Split memory

The third test in [field_checks.py](field_checks.py) observes the four
physical SRAM clocks, addresses and write controls in RTL and gate
simulation. It checks program loading, simultaneous starts, unaligned
writes and reads across a word boundary, byte 2047 and stopped clocks.
The [RTL testbench](tb.v) also drives the old 256 × 64 model as a
reference for each lane. Every instruction fetch must match the full
reference word. Each packet read must match its selected 32-bit half.

### Activity and power estimates

Run `make power` after a successful hardening run. The driver in
[scripts/power.sh](../scripts/power.sh) simulates the routed netlist with
[power_tb.v](power_tb.v). Both channels load the same [program](power_program.py).
The original seventeen cases cover stopped channels, waiting for TX, a UART frame,
dual SPI loopback, pulse transmission, two 4,096-clock delays, a deadline
while waiting on a pin and one SPI loopback with the other channel stopped.
They also cover a pin-only guard, a 2,048-clock pulse with and without a
deadline and a 15 kHz PS/2 frame with a deadline active during reception.
The single-channel SPI test is repeated on the other channel with identical bytes.
Two dual-channel workloads send a USB data packet and a minimum-length
Manchester Ethernet frame. Both check the drive mask and exact active duration.
Two more receive the corresponding reference waveforms, check for
unexpected output drive and verify the status, busy flag and byte count.
Three more cases send 0xA5 to both UART receivers after an idle gap in a
60,000-cycle window. `rx_quiet` leaves unrelated inputs still. `rx_noise`
toggles P7 at 5 MHz during the gap. `rx_extra` repeats that stimulus with
P7 added to lane 1's wake mask. All three check the received bytes.
The benchmark checks acknowledgement, running status, FIFO occupancy,
timer edges, guard state, captured width and the received PS/2 byte.
It excludes configuration and FIFO prefill. The initial
waveform captures internal cell pins as well as the top-level I/O.

OpenSTA reads the nominal routed SPEF and the matching standard-cell and
SRAM libraries at each corner. A profile with incomplete pin activity
annotation fails. Check per-workload reports under `test/output/power`.
Set `POWER_CORNERS=typ_1p20V_25C` for a quick typical-only comparison.
The [workload list](power_cases.txt) specifies the program, transfer count
and exact cycle window. The final falling edge settles before dump-off.
[Waveform preparation](../scripts/power_vcd.py) removes the dump-off
timestamp and expands binary vectors to their declared widths. The VCD
is overwritten per workload by default. Clock load, logic, SRAM internal
power and modeled leakage are included. Pad loading, external pull-ups,
board power and delay-induced glitch energy are outside the model.

For an independent check of the SRAM clock contribution, run
`POWER_KEEP_VCD=1 make power` and then
`python scripts/sram_energy.py` in the same WSL environment. This
retains a VCD per workload. The [audit](../scripts/sram_energy.py)
samples MEN, WEN and REN just before actual SRAM clock edges and
sums the IHP energy per operation. A second power analysis isolates the
other components with a temporary copy of the SRAM library in which
the A_CLK internal energy is zero. The original profiles and PDK stay
intact. The results are in `test/output/power/sram-audit/energy.csv`.
Run the audit with each layout's own netlist, SPEF and VCD files.

For a comparison of the old 256 × 64 and split 256 × 32 memories, run
`make power-audit CONTROL=path/to/previous/routed`. This [paired
audit](../docs/sram-power-audit.md) checks activity at the actual SRAM
clocks, restores read-output activity for power analysis and accounts for
pin energy and extracted loads. It writes all 60 pairs to
`test/output/sram-audit/full/comparison.csv`. The stock OpenSTA report alone
can misprice the SRAM clock and omit switching on the read path.
For the Revision 5 and 6 comparison, run
`python scripts/wake_report.py test/output/sram-audit/full` to count
core and interface pulses in both sets of VCDs.

### Simulation details

After `make setup-asic` and `make harden`, run `make test-gl` to repeat the pin
tests against the routed unpowered netlist. Gate simulation is functional,
without SDF. Post-route static timing analysis checks delays separately.
Icarus ignores the IHP timing checks that drive delayed flip-flop input
wires. [functional_cells.py](functional_cells.py) creates a zero-delay
copy under `sim_build/gl` with direct input connections. For the IHP x1
and x2 resettable flip-flops, it publishes the UDP result in the
nonblocking update phase of the same simulation time. This lets each
zero-delay clock branch sample the previous state before any new Q is
visible. In particular, the wait grant cannot capture a momentary zero
when the watchdog rolls from 0x8000 to 0x7fff. The PS/2 partial-frame test
crosses this boundary. Both sides of a power replay use the same view.
The PDK, UDP truth tables and routed netlist remain unchanged.

Each simulation replaces `test/results.xml` and `test/tb.fst`. Inspect the
waveform with `gtkwave test/tb.fst` or `surfer test/tb.fst`. The physical
precheck is a separate target, `make precheck`. Run `make verify` for the full
sequence.

## Packet checks

[packet_checks.py](packet_checks.py) runs against both the RTL and the
functional gate netlist. Its USB reference computes the CRC by MSB-first
division. Its Ethernet reference uses zlib. The fixtures drive the public
pins using independent clock phases, perturbed USB bit cells, changes of
carrier, unsolicited packets and deliberate errors. They verify the full
1,518-byte frame boundary, address filtering, USB token retries, buffer
bounds, packet clock cancellation and simultaneous channel activity.
The PHY model is digital and does not measure real board setup or hold.

The `jittered_phy_response` regression loads `sni_match` and `sni_reply`
together and drives independent 10 MHz clocks. Its [clock generator](sni_clocks.py)
applies seeded ±8 ns rising-edge offsets, including adjacent opposite extrema.
It uses all four combinations of fixed ±100 ppm frequency offsets and two
opposing frequency ramps. Thirteen PINGs sample the nine combinations of RX
high targets (35, 50, 65 ns) and TX high times (20, 25, 30 ns), including
extra phase pairs selected to exercise tight setup windows. The generator
adjusts RX high time to keep both halves within 35–65 ns. Each PONG must
match every bit including the FCS, both 24.7 ns before the TX edge and at
the edge. A bad FCS and a valid DROP must produce no response. Run this
subset with `make -C test COCOTB_TEST_MODULES=packet_checks COCOTB_TEST_FILTER=jittered_phy_response`.

The regression includes the estimated 10 ns pad and mux round trip by
default. To run a zero-delay control, activate the project environment and
run the following from the repository root.

```sh
SNI_PAD_ROUND_TRIP_PS=0 make -B -C test COCOTB_TEST_MODULES=packet_checks COCOTB_TEST_FILTER=jittered_phy_response
python -m cocotb_tools.check_results test/results.xml
```

The estimate splits evenly between incoming SNI clocks, data and
carrier (5 ns) and returning TX data and
enables (5 ns). Sampling the die outputs 5 ns earlier models the external
return path. This keeps the full 24.7 ns setup requirement at the PHY.
The monitor checks stability over the whole setup window and compares
actual edge data, FCS and output enables independently. It also counts
every pulse on TX_EN and both output enables so a brief pulse between
samples fails the test. Each reply must produce one pulse on each signal.
A setup violation fails the test after all exchanges have been checked. See the
[post-route sweep](../docs/sni-grid.md) for the full
phase and corner coverage.

```sh
make -B -C test COCOTB_TEST_MODULES=packet_checks
python -m cocotb_tools.check_results test/results.xml
```

Run these commands from the activated project virtual environment. The
ordinary `make check` and `make test-gl` targets already include this suite.
