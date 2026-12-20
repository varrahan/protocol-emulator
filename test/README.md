# Verification

In Ubuntu or WSL, run `make setup` then `make check` from the repository root.
The [tool tests](test_tools.py) check image encoding, branch and dispatch
bounds, input validation, timeouts and rejection. [cocotb](test.py) drives only
the top-level pins at 16,666 ps per clock. It uses the IHP functional SRAM model
in both RTL and gate simulations.

| Test | Observations |
| --- | --- |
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
| UART start validation | Reject low pulses of 1, 3, 180 and 259 clocks. Receive back-to-back bytes at four bit periods and halt on a low stop bit |
| PS/2 receiver | Send frames at 15 kHz. Recover from a stalled frame, reject parity and stop errors, and verify the raw bytes from valid frames |
| SPI controller | Check both clock polarities and phases, full duplex data, CS and edge spacing |
| SPI channel to channel | Wire the two sets of pins together, exchange queries and an eight-byte running sum burst, and check for contention |
| SPI responder | Abort an incomplete frame, exercise all four dispatch entries and two default commands, then check for high impedance |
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

The two RTL-only [activity tests](power_checks.py) check ring writes,
clocked loader cycles, 128 stopped clocks and a 64-clock empty TX wait.
Status reads leave the stopped execution bank idle. Each host TX nibble
clocks that bank once and leaves its timing counters idle.
After the initial setup, each SPI byte takes 104 system clocks, 19 execution
clocks, 103 timing clocks and three SRAM reads. The testbench starts the
clock low to latch reset before the first rising edge. [clock_gate.v](clock_gate.v)
is a low-phase latch model for RTL simulation. The routed netlist uses the
IHP library cells. Both flows run the same 31 functional tests.
`make check-layout` also runs a min/max path check on every integrated gate enable and
checks for minimum clock pulse-width and period violations.

The watchdog tests replace a 16-clock deadline with a one-clock deadline
and check that the interrupt fires before the original deadline. They also
disarm a live count and cancel a pulse while preserving a completed capture
on the other lane. The RTL pulse counters require exactly 1,024 watchdog
edges for a 1,024-clock wait. The execution and context banks wake on
the final edge. A pin-only abort consumes no watchdog pulses.

### Activity and power estimates

Run `make power` after a successful hardening run. The driver in
[scripts/power.sh](../scripts/power.sh) simulates the routed netlist with
[power_tb.v](power_tb.v). Both channels load the same [program](power_program.py).
The thirteen cases cover stopped channels, waiting for TX, a UART frame,
dual SPI loopback, pulse transmission, two 4,096-clock delays, a deadline
while waiting on a pin and one SPI loopback with the other channel stopped.
They also cover a pin-only guard, a 2,048-clock pulse with and without a
deadline and a 15 kHz PS/2 frame with a deadline active during reception.
The single-channel SPI test is repeated on the other channel with identical bytes.
The benchmark checks acknowledgement, running status, FIFO occupancy,
timer edges, guard state, captured width and the received PS/2 byte.
It excludes configuration and FIFO prefill. The initial
waveform captures internal cell pins as well as the top-level I/O.

OpenSTA reads the nominal routed SPEF and the matching standard-cell and
SRAM libraries at each corner. A profile with incomplete pin activity
annotation fails. Check per-workload reports under `test/output/power`.
Set `POWER_CORNERS=typ_1p20V_25C` for a quick typical-only comparison.
The VCD is overwritten per workload. Clock load, logic, SRAM internal
power and modeled leakage are included. Pad loading, external pull-ups,
board power and delay-induced glitch energy are outside the model.

### Simulation details

After `make setup-asic` and `make harden`, run `make test-gl` to repeat the pin
tests against the routed unpowered netlist. Gate simulation is functional,
without SDF. Post-route static timing analysis checks delays separately.
Icarus ignores the IHP timing checks that drive delayed flip-flop input
wires. [functional_cells.py](functional_cells.py) creates a zero-delay
copy under `sim_build/gl` with direct input connections. It preserves the
cell logic and UDPs, leaving the PDK and routed netlist untouched.

Each simulation replaces `test/results.xml` and `test/tb.fst`. Inspect the
waveform with `gtkwave test/tb.fst` or `surfer test/tb.fst`. The physical
precheck is a separate target, `make precheck`. Run `make verify` for the full
sequence.
