# Historical 60 MHz architecture study

These measurements predate the integrated parallel event matcher. See
[the current physical report](physical.md) and [instruction set](architecture.md)
for the implemented revision.

We evaluated two isolated prototypes using the same 8 × 4 footprint,
16.666 ns clock constraint, pinout, SRAMs, power integration, standard-cell
libraries and timing constraints. Both preserved a single independent rule
lookup per channel per cycle. The [integrated channel](../src/protocol_channel.v)
now combines the stateful prototype with parallel pin and deadline guards.

**Original recommendation.** Integrate the stateful variant with the second
set of physical settings. It adds autonomous data handling
for 4.66 percentage points of core area and clears the three configured
timing corners. It trades 53 ps of worst setup slack for more capability
at the same clock. The queue-only variant gives more setup headroom if
we plan to extend the branch path. Keep the two independent program banks
and defer increasing their depth.

## What the area buys

| Design | Core used | Standard cells before fill | Routed wire | Sequential cells |
| --- | ---: | ---: | ---: | ---: |
| Baseline, single-byte mailboxes | 21.03% | 67,710 µm² | 273.5 mm | 359 |
| Eight-byte TX and RX queues per channel | 24.11% | 104,907 µm² | 319.9 mm | 663 |
| Queues plus four byte registers and actions per channel | 25.05% | 116,343 µm² | 350.0 mm | 729 |
| Same stateful RTL, tighter route | 25.69% | 123,976 µm² | 356.6 mm | 729 |

The 1.208 mm² core already contains two 784.48 × 118.78 µm program SRAMs.
Their combined 15.43% footprint is fixed for every run. The
remaining percentage includes space needed for placement, routing, clock
distribution, power and hold repair. Changes in utilization include the
physical implementation overhead of each run.

## Timing across corners

Values are worst setup / worst hold slack in nanoseconds, from extracted
post-route STA. Higher positive values give more margin.

| Standard-cell corner | Baseline | Queues | Queues + state | Tighter route |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | +2.2645 / +0.6277 | +3.0525 / +0.6240 | +2.2903 / +0.6225 | +2.2112 / +0.6474 |
| Typical, 1.20 V, 25 °C | +7.6783 / +0.3090 | +8.1848 / +0.2912 | +7.6936 / +0.2819 | +7.6487 / +0.3207 |
| Fast, 1.32 V, −40 °C | +10.8309 / +0.1174 | +11.0747 / +0.1023 | +10.8612 / +0.0956 | +10.3898 / +0.1217 |

The installed IHP flow pairs the fast cells with the available −55 °C SRAM
view and uses nominal extracted interconnect at all three corners. Each
design column represents one placement and route. The setup improvement in the queue run
can reflect placement and buffering. It does not establish a frequency gain
from adding registers. Hold depends on short paths and clock skew, so lowering
the clock frequency alone cannot fix a hold violation.

- **Baseline.** The worst slow path goes from lane 1 SRAM bit 46 (predicate
  select) to age bit 7. SRAM clock-to-output alone consumes 5.51 ns. Worst
  setup at a next-address pin is +4.836 ns. The TX shifter sets fast hold.
- **Queues.** SRAM to RX queue occupancy sets slow setup, followed closely
  by the timer. The fast hold path runs from a queue data bit to its head
  register. The number of fast hold endpoints below 0.20 ns rises from
  77 of 533 to 248 of 837. The 0.20 ns threshold is a diagnostic choice.
- **Queues + state.** SRAM to the lane 0 loop counter sets slow setup. Fast hold
  is now a short path from RX queue storage to its registered head. This
  implementation has one maximum transition violation at every corner.
  At the slow corner, lane 0 SRAM address bit 5 takes 1.025 ns to transition
  against a limit of 0.595 ns. Positive setup slack alone is insufficient.
- **Tighter route.** The same stateful RTL now has its slow path from
  lane 0 SRAM bit 28 to the TX shifter. Fast hold is from the lane 1 RX
  queue write pointer to queue storage. The number of fast hold endpoints
  below 0.20 ns falls from 314 to 198 out of 903. All three corners have
  positive setup and hold with zero slew and capacitance violations. The
  original address pin now shows 0.141 ns transition on its reported slow
  setup path.

The second stateful route shortened the placement and global-route repair limits
from 200/230 µm to 160/150 µm, raised the post-global-route slew margin
from 25% to 35%, and raised hold repair margins from 0.10/0.05 ns to
0.135/0.10 ns. These changes were tested together. The clock period and
SDC did not change.

All experimental builds stopped after extracted STA with zero detailed-route
errors, disconnected pins or antenna violations. The experiments exclude
final power continuity, LVS and TT precheck. The early PDN warnings reflect
the two-step [SRAM power flow](physical.md) and still require final checks.
At the time of this study, only the original design had completed that flow.

The recommended design passed 13 RTL and 13 functional gate tests across
the simulation runs. These comprised the ten original test scenarios with
three one-byte capacity expectations updated, plus queue bursts and overflow,
a sustained stream, and stateful replies. Functional gate simulations use
the IHP models without SDF. The timing numbers above come from static analysis.

## Throughput and response latency

**Bursts.** Each channel has its own eight-byte TX and RX FIFOs with registered
heads. The host status bits mean room to enqueue and data available. The
`tx` and `space` predicates test availability and capacity respectively.
Existing programs keep the same rule timing. Host code relying on one-byte
backpressure needs a compatibility mode or an updated flow-control contract.

Both lanes ran simultaneous SPI mode 0 loopbacks at 5 MHz. Tests queued 8,
5, 8, 1 and 7 bytes per lane in successive bursts, checked byte order and
wraparound, rejected a ninth TX byte, and verified a fault on an unconsumed
ninth RX push. The eight-byte burst spans 830 clocks from first CS assertion
through last release, about 13.83 µs. Successive bytes start 104 clocks
apart, about 577 kB/s per lane per direction during a burst.

A second test used the simulated four-clock-per-command host, prefilling
eight TX bytes per lane and refilling and draining both sides while running.
Both lanes exchanged 64 bytes each at exactly 104 clocks between every
pair of CS assertions. This also passed on the first and second stateful gate netlists.
The 1.15 MB/s combined rate in each direction is a measured simulation
result for this program and host. It is a useful benchmark for a future
hardware host.

The blocking Python driver spends at least three 1 µs delays per successful
command. A normal send and receive use six commands in total, so their
combined delay alone is at least 18 µs for one exchanged byte. Deeper queues
absorb jitter. Continuous traffic needs either local responses or faster
host service. A burst mode could select a lane once, transfer paired TX/RX
nibbles under the existing toggle handshake, and expose queue credits.
For both lanes continuously exchanging bytes at this rate, budget 2.31 MB/s
aggregate host payload, excluding control overhead.

**Sample timing.** The two input synchronizers impose a fixed latency. The
original query samples on the row that raises SCK. Splitting the high
half-period and reading the synchronized input two clocks later samples
the level near the intended edge. The query grows from 36 to 44 rows,
retains the same SCK period and leaves the responder unchanged.

| SCK | Clocks per half-period | Original sample | Sample delayed 2 clocks |
| --- | ---: | --- | --- |
| 3 MHz | 10 | Passed through +3 | Passed through +3 |
| 5 MHz | 6 | Passed at +0 only | Passed through +2 |
| 6 MHz | 5 | Failed at +0 | Passed through +1 |
| 7.5 MHz | 4 | Failed at +0 | Passed at +0 only |

Each +1 means one additional 60 MHz clock of return-data delay in the
testbench, with ideal outbound wires. RTL and the baseline functional gate netlist agreed throughout. The sweep checked 0..3 clocks,
four dispatch hits and one miss per point. It checked all 256 opcodes
at three points, original 5 MHz at +0, adjusted 5 MHz at +2, and adjusted
7.5 MHz at +0. These are functional simulations. The discrete delays do
not model pad setup, continuous phase, metastability or physical board
loading. Start board characterization at the existing 3 MHz demo rate.
The 5 MHz delayed sample is the more useful next target for margin.

## Programming model under test

The stateful design adds four independent bytes per lane and reuses five
unused auxiliary codes. A new flag is consumed by a subsequent row to
keep arithmetic separate from the immediate branch decision.

| Code | Proposed operation using register selected by immediate bits 1..0 |
| --- | --- |
| 10 | Save the received byte |
| 11 | Load the TX shifter from the register |
| 12 | XOR the received byte into the register |
| 13 | Add the received byte modulo 256 |
| 14 | Latch whether the register equals the received byte |

Operations consuming RX include the sample taken on that row. Predicate
7 with argument bit 0 set reads equality. Argument zero retains the peer
marker. The current assembler emits zero for peer. Programs using reserved
bits need validation before migration. The prototype tests both outcomes of
a state-dependent reply on every register in both lanes. The comparison
uses the result of a previous save, wrapping addition and XOR.

For example, a sensor emulator could store the last configuration byte and
respond to a later read from that register. In the prototype this costs a
save row after receiving data and a restore row before transmitting it.
Use that case to benchmark autonomous response time, including the last
input bit, decode and the first required output bit.

## Options considered before integration

Start with software-selectable FIFO depth or an explicit capabilities
register, assembler support for stateful instructions, and a sample offset
parameter in the existing SPI program. For the next hardware extension, add
a local edge capture flag and an independent deadline counter before
changing the sequencer. This would let a single rule wait for a clock edge,
deselect, or time out, without polling each condition in turn. Preserve
the contract that an invalid branch or abort releases output enables.
Avoid another combinational comparison tree on the SRAM-to-TX path.

| Option | Potential gain | Cost or constraint |
| --- | --- | --- |
| Local edge capture, sticky events, separate timeout | Wait for an edge or deadline concurrently, detect aborted transfers, measure pulse width | Define simultaneous event priority and overrun handling. Register flags before the predicate path |
| Programmable shifter with phase and bit count | Reuse shift sequences across SPI, UART and custom frames, reduce row count | Define ownership of each pin and immediate release on stop or fault. Keep two-stage synchronization |
| Per-channel 256 × 8 scratch SRAM | 256 bytes per channel for autonomous replies, device maps or replay | Two 1P macros add 2.91 percentage points in raw area. A single port needs scheduling and a registered read result |
| Double program depth | Larger classifiers and more protocols resident at once | Replacing both banks with 512 × 64 adds 9.42 points before logic. Two 8-bit branch fields need a paging or addressing change |
| Four independent engines | More simultaneous low-pin-count protocols | Two more program SRAMs alone add 15.42 points. Eight pins permit only two independent four-wire buses. Shared pins require explicit ownership |

Additional macro figures use installed LEF dimensions only. They exclude
routing and PDN changes. The current power stripes run vertically and
depend on SRAM column positions. A second row of different macros would
need a fresh power-integration check. The largest current image occupies
82 of 256 rows. Program depth is a low priority for these workloads.

**Acceptance for a production revision.** Preserve the one-row-per-clock
contract and deterministic synchronized start. Require positive setup and
hold, no slew, capacitance or routing violations at the configured corners,
then rerun the full pin regression, queue concurrency cases, final power
checks, LVS and TT precheck. For placement robustness, repeat with changed
placement conditions before treating small positive hold margins as durable.
