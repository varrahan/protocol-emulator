# Stopped power at 60 MHz

The [fourteen-gate reference](power-clock-tree.md) uses **427.9 µW** with both programs loaded,
neither channel started, quiet pins and the external clock running. The
14 channel gates already suppress every downstream clock pulse. The
largest remaining cost is getting the clock to the inputs of those gates,
the SRAMs and the 47 registers that still see every edge.

**The shared gate with hold repair gives the largest quiet-idle
saving with unchanged input synchronization.** It cuts typical stopped
power by **44.6%**. With quiet pins, 20% stopped time covers the
active cost across all measured workloads. The trial had just
38.5 ps of worst hold margin. A separate gate per channel
is preferable for sustained single-channel SPI. For continuous
two-channel operation the fourteen-gate reference beats both variants.

The **bundled** alternative saves **58.6%** at quiet idle and reduces
power in all 39 standard workload and corner pairs. Consider it first
if the external payload timing can be guaranteed by every host and
reviewed as a clock-domain crossing.

These trials ended at extracted timing. The selected shared gate with
hold repair was subsequently built from scratch. See [physical
verification](physical.md) and [the production comparison](power.md).

## What draws power

The typical-corner cell totals below are disjoint. Each group includes
its leakage. The buffer row includes the dummy loads, with **69.4 µW**
of the row in the 33 latency-balancing buffers.

| Reference component | µW | Share |
| --- | ---: | ---: |
| Ungated clock buffers and dummy loads | 201.89 | 47.2% |
| 16 pin input synchronizer flops | 49.97 | 11.7% |
| 14 host payload synchronizer flops | 44.92 | 10.5% |
| Two request synchronizer flops | 6.22 | 1.5% |
| Eight previous pin samples | 25.09 | 5.9% |
| ACK, error, channel select and four reply bits | 23.29 | 5.4% |
| 14 integrated channel clock gates | 13.26 | 3.1% |
| 64,085 decoupling cells | 49.77 | 11.6% |
| Other logic, two SRAMs, gated flops and local trees | 13.52 | 3.2% |

Individual rows are rounded. The per-cell sum differs from OpenSTA's total by 0.034 µW. OpenSTA
groups 265.25 µW under clock, 151.44 µW under sequential, 5.84 µW
under combinational and 5.37 µW under memory. The clock figure includes
the decoupling cells. Of the total 52.67 µW of leakage, 49.77 µW
comes from those cells. Their contribution ranges from 12.41 µW slow
to 184.77 µW fast. The fast corner has less room for percentage
savings from clock gating alone. Keep the decoupling until a separate
power integrity analysis establishes what the grid needs.

We counted the high phases at each routed clock pin for 1,024 cycles.
Both SRAM clock pins pulsed in the reference while both memory enables
stayed low. The SRAM model still reports 5.37 µW in the quiet gated
trials. No extra memory saving is credited. All 940 channel flops had
quiet clocks throughout the reference window.

## Where to put the gate

* **Shared** adds one IHP latch-based clock gate above both channel
  trees, both SRAM clock ports, pin history and the host response
  registers. Its enable is `reset || request || (|running)`. A synchronized
  request opens the gate for the usual ACK edge. START samples pin history
  before the first rule executes. Debug reads still see live synchronized pins.
* **Shared + repair** uses the same RTL and placement. After global
  routing, `RUN_POST_GRT_RESIZER_TIMING=true` and
  `GRT_RESIZER_HOLD_SLACK_MARGIN=0.18` add 127 hold buffers. This margin
  guides implementation. All final constraints remain unchanged.
* **Split** uses one gate per channel, each with its four history bits,
  plus a separate response gate. Each channel wakes for reset, a host
  request or its own running flag. Either request wakes both channels,
  including simultaneous START. The response gate wakes for reset or a request.
* **Bundled** uses the shared gate, keeps the request and all eight
  pins double-synchronized and removes 14 host payload flops. The decoder
  sees `ui_in[6:0]` only while the synchronized toggle differs from ACK.
  This choice depends on the [host timing contract](architecture.md).
* **Wide** reuses the shared placement with 110 µm buffer spacing.
  All other trials use 75 µm. Reducing the clock delay buffer derate
  to 50% or 25% gave identical post-CTS databases to the shared case.

All variants except Bundled retain both synchronizer stages for every input.
None switches off a supply. Reset includes deselection. The parent gate
never uses a raw host bit or the first synchronizer stage.

## Routed results

Power is estimated core power in µW. “Live” counts the CTS buffers and
flip-flops that receive every clock edge in the quiet window. The setup
and hold columns give the worst extracted slacks across all three
corners in ns. Rows that fail a check are included for diagnosis.

| Tree | Live buffers / FFs | Slow | Typical | Fast | Typical saving | Setup | Hold | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 60 / 47 | 324.5 | 427.9 | 660.4 | — | +2.3580 | +0.1110 | Pass |
| Shared + repair | 32 / 32 | 172.6 | 237.1 | 422.6 | 44.6% | +1.6786 | +0.0385 | Pass |
| Split | 46 / 32 | 215.6 | 291.6 | 490.9 | 31.9% | +1.7938 | +0.0469 | Pass |
| Bundled | 28 / 18 | 124.1 | 177.2 | 348.9 | 58.6% | +2.8163 | +0.0713 | Pass |
| Shared | 32 / 32 | 172.3 | 237.1 | 422.9 | 44.6% | +1.6774 | -0.0755 | Hold |
| Wide | 33 / 32 | 173.5 | 238.7 | 425.0 | 44.2% | +1.5461 | -0.1007 | Hold + fanout |

Adding the repair step moved worst hold from −75.5 ps to +38.5 ps.
The new limiting path is still from a synchronized pin to the history
bank, now on bit 3. Typical stopped power changed by just 0.026 µW.
The repaired tree uses 462 CTS buffers in total. Only 32 remain active
while stopped, compared with 60 of 414 in the reference. The ungated
tree drops from 201.9 to 70.4 µW. History and reply flops together fall
from 48.39 to 0.04 µW. The remaining large costs are 102.3 µW in the
input synchronizers, 70.4 µW in the ungated tree and 49.75 µW in
decoupling leakage. These account for about 94% of stopped power.

The original shared tree fails three fast hold paths. On the worst path
from `pin_sync[1]` to pin history, the capture clock arrives 337 ps
after the launch clock. A longer clock period would leave the same hold
problem. The wide tree has four fast hold violations and five fanout
violations at each corner. Four FIFO clock buffers each drive 16 loads
and one other driver sees 10, against a maximum of eight.

### Timing for the candidates that pass

All values are in ns. Each row includes a separate check of every clock
gate's enable input. All rows have zero setup and hold TNS, clean
minimum pulse and period checks, no max slew, capacitance or fanout
violations, zero routing DRC and antenna errors and no disconnected pins
reported by the flow.

| Tree | Corner | Gates | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Shared + repair | Slow | 15 | +1.6786 | +0.5868 | +2.6400 | +1.2312 |
| Shared + repair | Typical | 15 | +7.3508 | +0.2505 | +7.9350 | +0.6797 |
| Shared + repair | Fast | 15 | +9.9491 | +0.0385 | +10.7609 | +0.3551 |
| Split | Slow | 17 | +1.7938 | +0.6269 | +2.6178 | +0.9600 |
| Split | Typical | 17 | +7.3935 | +0.2819 | +7.9397 | +0.5051 |
| Split | Fast | 17 | +9.9451 | +0.0469 | +10.8851 | +0.2432 |
| Bundled | Slow | 15 | +2.8163 | +0.5826 | +3.1675 | +1.3196 |
| Bundled | Typical | 15 | +8.0164 | +0.2498 | +8.2624 | +0.7258 |
| Bundled | Fast | 15 | +10.0370 | +0.0713 | +10.7615 | +0.3889 |

Each 8 × 4 trial uses one ×8 clock input buffer and ×2 CTS buffers.
All runs use the [same 16.666 ns constraints](physical.md), 0.25 ns
clock uncertainty, 0.95/1.05 derates and a 3.3332 ns I/O delay.
Slow is 1.08 V at 125 °C, typical is 1.20 V at 25 °C and fast is
1.32 V at −40 °C with the matching −55 °C SRAM view. The three
configured PVT corners use one nominal extracted SPEF per layout.

## When power savings apply

A separate check ran both programs before taking another 1,024-cycle
quiet window. In the STOP case, both channels drove pins before the host
stopped each one. In the HALT case, a pin abort redirected each running
program to a HALT rule. We checked the running flags and pin release,
and verified that all gated clock outputs stayed low in both windows.

| Previous activity at typical | Reference | Shared + repair | Split | Bundled |
| --- | ---: | ---: | ---: | ---: |
| Host STOP (µW) | 431.4 | 239.9 | 294.4 | 178.7 |
| Program HALT (µW) | 433.3 | 241.2 | 295.6 | 178.7 |

The repaired shared gate saves 44.4% after STOP and 44.3% after HALT.

The noise and polling tests run for 3,072 clocks at the typical corner.
The table reports total core power in µW.
In the two noise tests all listed bits switch together at 5 MHz,
without toggling REQ. Polling alternates live pin and revision reads.

| Stopped activity | Reference | Shared + repair | Split | Bundled |
| --- | ---: | ---: | ---: | ---: |
| Quiet | 427.9 | 237.1 | 291.6 | 177.2 |
| Eight pin inputs | 487.7 | 286.2 | 338.3 | 222.8 |
| Seven payload inputs | 517.0 | 325.3 | 383.1 | 191.1 |
| Read every 64 clocks | 433.3 | 246.5 | 300.8 | 185.5 |
| Read every four clocks | 507.1 | 389.0 | 439.7 | 406.6 |

The added parent gates stayed closed throughout both noise windows. They
pulsed 48 or 768 times during polling, once per read. The 14 original
channel gates stayed closed even during those reads. Frequent polling
therefore changes the ranking. A possible follow-up is to wake only
the reply bank for read-only commands, using synchronized command bits
and checking all state-changing commands and simultaneous START.

### Other workloads

Typical core power in µW for the [standard windows](power.md#workloads).
A program waiting on a predicate still has its running bit set.
Both channels run except in the two single-channel SPI cases.

| Workload | Reference | Shared + repair | Split | Bundled |
| --- | ---: | ---: | ---: | ---: |
| TX wait | 433.7 | 469.6 | 469.2 | 407.3 |
| Pin guard | 425.0 | 460.9 | 460.4 | 398.6 |
| Capture | 1055.0 | 1101.5 | 1079.7 | 1010.0 |
| Deadline | 598.5 | 631.7 | 635.7 | 571.5 |
| Capture + deadline | 1230.1 | 1274.0 | 1256.6 | 1184.5 |
| PS/2 receive | 585.4 | 618.9 | 622.4 | 558.5 |
| Timed wait | 787.7 | 826.0 | 829.4 | 759.4 |
| UART TX | 799.8 | 838.3 | 841.4 | 773.4 |
| Pulse train | 834.8 | 870.1 | 874.1 | 806.5 |
| SPI channel 0 | 749.8 | 780.4 | 691.3 | 722.5 |
| SPI channel 1 | 750.2 | 786.9 | 707.8 | 719.7 |
| Dual SPI | 1070.0 | 1101.5 | 1104.1 | 1036.0 |

* **Shared + repair** reduces quiet stopped power by 46.8% slow,
  44.6% typical and 36.0% fast. All 36 active comparisons cost more
  power, from 2.55% to 8.75%. The highest break-even fraction
  occurs during capture and is just over 19.6%.
  Typical dual SPI breaks even at 14.17%.
* **Split** saves 7.80% on SPI channel 0 and 5.65% on SPI channel 1
  at typical. It costs 3.19% more for dual SPI. The highest break-even
  fraction over all the active comparisons is 23.4% during timed waits.
* **Bundled** saves 2.97–7.20% across the 36 active comparisons. At
  four clocks per read, the repaired shared tree uses 389.0 µW and
  beats the bundled trial at 406.6 µW. This illustrates the sensitivity
  to the actual host traffic.

For an active-power penalty A and a quiet stopped saving S, the
break-even stopped fraction is A / (A + S). This time-weighted
estimate excludes setup and transition traffic. Frequent polls reduce S.
Both SPI single-channel windows save power with the split tree, so
neither needs a minimum idle interval.

### Host timing for the bundled alternative

This trial removes the payload synchronizers. The host must set
all seven payload bits at least one chip clock before toggling REQ and
hold them through ACK, including receiver hold time. The [reference
driver](../tools/host.py) uses a 1 µs guard. Direct timing paths exist
from each payload bit to all 14 secondary clock enables. None reaches
the parent enable. Under the standard timed input constraints, worst
payload setup and hold are +5.965 and +2.175 ns. For the enable paths
alone they are +7.328 and +3.283 ns. These margins do not validate an
arbitrarily timed external source. Review host skew, hold after ACK,
reset behavior and clock-domain crossing constraints before adoption.

## Verification scope

* All three top-level RTL alternatives passed lint and 33 tests each.
  A separate side-by-side run passed 34 tests with 584,963 matching
  cycles, comparing host response, pin drive and enables, PCs and marks
  while selected and out of reset.
* Each of the five routed trial netlists passed 32 gate-level tests,
  including a stopped wake-up test for live debug, ACK latency, the
  first active edge, single and simultaneous starts, and deselection.
  All 128 payloads at 32 request phases yielded 4,096 matching pin
  responses per trial under the digital model.
* The 13 standard windows at three corners use fully annotated
  gate-level VCD activity, extracted interconnect and Liberty power.
  The STOP, HALT, noise and polling tests use the typical corner. Estimates
  exclude delay-induced glitches, pads, external pull-ups and board
  power. Digital simulation cannot test metastability.
* The experiments stop at LibreLane `OpenROAD.STAPostPNR`. The separate
  production checks cover only the selected shared gate with hold repair.
