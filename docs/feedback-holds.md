# Feedback hold repairs in the single-gate FIFO layout

This study predates the [routed packet configuration gates](packet-gates.md).
The terms *active* and *production* below refer to the baseline in this study.

The [original 60 MHz layout](fifo-single.md) has 2,729 hold delay cells.
Of those, **1,635 (59.9%)** have their tightest hold path from a register
back to its own data pin. They occupy about 26,699 µm², or 2.21% of the
core. The packet clock branches, FIFO backing arrays and context clock
branches account for **1,369 of those cells (83.7%)**.

## Which blocks carry the delays?

Each cell is counted once, according to its worst path across the three
extracted corners. All 1,635 are limited at fast. Multiple cells can
protect one register, and a single cell can protect several paths. These
assignments cover **1,555 distinct register inputs**. Of those, 1,476
account for one cell apiece, 78 account for two and one accounts for three.

| Clock branch | Cells | Registers | After CTS | After global routing | Removed at 110 ps | Removed at 75 ps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Packet engine | 822 | 804 | 755 | 67 | 24 | 47 |
| RX FIFO storage | 161 | 128 | 161 | 0 | 33 | 33 |
| TX FIFO storage | 127 | 124 | 126 | 1 | 4 | 4 |
| Context | 259 | 250 | 241 | 18 | 1 | 7 |
| Execution | 140 | 130 | 109 | 31 | 8 | 16 |
| Timing | 70 | 67 | 65 | 5 | 1 | 1 |
| Watchdog | 33 | 29 | 25 | 8 | 5 | 6 |
| Loader | 12 | 10 | 10 | 2 | 1 | 2 |
| Packet byte counter | 10 | 10 | 9 | 1 | 0 | 1 |
| Shared core | 1 | 1 | 1 | 0 | 0 | 0 |
| **Total** | **1,635** | **1,555** | **1,502** | **133** | **77** | **117** |

The last two columns are alternative trials relative to the active build.
The [register breakdown](feedback-holds.csv) groups by the last clock
gate and the synthesized register name, combining both lanes and all bit
indices. It also shows the two lanes separately. Some synthesized names
are aliases, so the clock branch is the most reliable ownership boundary.

* The packet branches split almost evenly between lanes 0 and 1, with
  407 and 415 repairs. The programmable polynomial, initial CRC value,
  final XOR mask and expected residue account for 65, 59, 64 and 64
  respectively. Other large fields include the command argument (74),
  running CRC (51) and literal (45). The byte counter has a separate gate.
* The four FIFO arrays account for 288 cells on 252 bits. For 256 of the
  cells, the only combinational logic on the limiting path is one mux.
  There are 37 opportunities in the 110 ps trial without adding any gates.
* Context includes capture registers (77), scratch storage (64), WATCH
  mask, value and branch addresses (64), sequencer timing settings (48),
  cause (4) and equality flags (2).

## Why the clock tree cannot fix these loops

The [single-gate FIFO](../src/protocol_channel.v) clocks 64 backing bits
on a write. The selected byte receives new data. Other bytes retain the
old value through a short path from Q to D. Packet configuration words
use the same pattern when the packet engine updates unrelated state.
Across all branches, 587 of the 1,635 cells protect paths with exactly
one mux as their only data logic. Others have short combinations of
gates, including arithmetic and state updates.

Both ends of a self-loop see the same clock pin. After common-path
correction, the residual clock skew is zero to within 0.001 ps of
report precision. Changing insertion delay shifts both ends equally.
Slowing the clock also leaves the same-edge hold requirement unchanged.
The 250 ps hold uncertainty still applies.

For example, the fast path on `lane1.txq.data[0][3]` has these contributions.

| Contribution | Time |
| --- | ---: |
| Clock to Q | 112.2 ps |
| Feedback mux and wiring | 67.6 ps |
| Earliest data arrival without the repair arc | 179.7 ps |
| Required time, including −19.8 ps library hold | 230.2 ps |
| Slack without the repair arc | −50.5 ps |
| Delay through `hold4917` | 239.5 ps |
| Extracted slack with the repair | +189.0 ps |

The median delay cell contributes 245.7 ps, while median reported
slack is 218.7 ps. Subtracting each cell's own arc from its fast limiting
path makes **1,124** of the 1,635 estimates negative. Subtracting all
repair arcs on each reported path gives a median of **−39.7 ps**.
These arithmetic screens hold the wires, loads and path choice fixed.
Large positive slack after repair can simply reflect the available
delay step. OpenROAD inserted 91.9% of the remaining feedback cells
after CTS with a 40 ps hold margin. The remaining 133 came from the
120 ps global-route repair pass.

### What happens if all feedback delays disappear?

In a diagnostic run, OpenSTA zeroed only the A-to-X delays on these
1,635 cells using an SDF overlay on the active extraction. It recalculated
the worst path to each violating endpoint with the standard constraints.
Physical signoff for both trials used fresh extraction without the overlay.

| Corner | Failing pins | Self-loop | Other, same branch | Cross-branch | SRAM | Worst hold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Slow | 5 | 0 | 0 | 5 | 0 | −67.7 ps |
| Typical | 17 | 0 | 8 | 9 | 0 | −138.8 ps |
| Fast | 1,202 | 1,132 | 49 | 17 | 4 | −178.7 ps |

At every corner the worst exposed path runs from `lane0.stream.tx[3]`
to `lane0.stream.source[3]`, crossing from the execution gate to the
packet gate. It traverses `hold4879` and `hold4880`, which the active
reports assign to two different self-loops. This is why a feedback-only
exception or a blanket deletion would miss real timing checks.

## How to prune additional cells

The [existing selector](../scripts/select_holds.py) uses a 110 ps minimum
estimated margin on affected paths. It protects cells with complex
fanout or long connections, checks candidates individually, then probes
the selected cells together. Of the 1,635 remaining feedback cells,
493 fall outside the local wiring rules, 1,020 did not pass the first
individual screen and 122 passed individually but failed the joint screen.

The 122 individually promising cells cover only 77 destination pins.
On the active extraction, zeroing all 122 arcs together caused 41
fast-corner hold violations with worst slack of −49.1 ps. For example,
`hold5505` and `hold5506` lie on the same RX mux path into
`lane1.rxq.data[1][3]`. Removing both spends the same slack twice.
Keeping one of those cells avoids that problem.

The first trial chose **at most one additional cell per destination**.
It ranked candidates by the worse of the original and current individual
margin estimates across all corners, then retested the full set alongside
the original 329 removals. Of the 77 extra selections, 68 were on
reported paths with two repair cells. The second trial lowered the
selection threshold to 75 ps and screened the combined set again,
rejecting two extra candidates that failed the joint margin. Its 117
extra removals include all 77 from the conservative trial.

## Rerouted trials at 60 MHz

The 110 ps trial uses the existing screening
margin, recovers 77 cells and costs about 2.2 ps of worst hold slack.
The 75 ps trial recovers another 40 cells for about 7.7 ps more hold
margin spent. The screens affect candidate selection only. Neither
trial changes STA constraints or the active design.

| Routed metric | Active | 110 ps trial | 75 ps trial |
| --- | ---: | ---: | ---: |
| Pruned from the original 3,058 | 329 | 406 | 446 |
| All hold cells | 2,729 | 2,652 | 2,612 |
| Assigned to self-feedback after extraction | 1,635 | 1,572 | 1,532 |
| Additional physical cells removed | 0 | 77 | 117 |
| Lowest hold slack at newly selected D pins | — | 112.4 ps | 77.9 ps |
| All timing repair buffers | 5,211 | 5,134 | 5,094 |
| Standard cells | 22,519 | 22,443 | 22,403 |
| Core utilization | 40.92% | 40.81% | 40.76% |
| Wire length, µm | 983,734 | 983,350 | 983,001 |
| Vias | 145,690 | 145,498 | 145,358 |

All extra removals came from the original feedback group. Rerouting
changed which path was tightest for some surviving cells. In the
110 ps trial, 23 cells gained a feedback classification and nine lost
it. In the 75 ps trial, 24 gained it and ten lost it. That net change
of 14 explains why the feedback count fell by 63 or 103 while the
physical count fell by 77 or 117. Both trials retained `hold5505`,
removed `hold5506` and measured +190.3 ps at the example RX input.

Each pair below gives **setup / hold slack in ns**. The clock period was
16.666 ns with 0.25 ns uncertainty, 20% I/O delays and 0.95/1.05 derates.
Setup and hold TNS were zero for every entry. Each layout used its own
nominal SPEF at all three IHP PVT corners. The fast SRAM view is −55 °C.

| Logic corner | Active | 110 ps trial | 75 ps trial |
| --- | ---: | ---: | ---: |
| Slow · 1.08 V · 125 °C | 1.4843 / 0.3703 | 1.4766 / 0.3702 | 1.5236 / 0.3702 |
| Typical · 1.20 V · 25 °C | 6.7733 / 0.2526 | 6.7749 / 0.2490 | 6.7971 / 0.2501 |
| Fast · 1.32 V · −40 °C | 8.9449 / 0.0878 | 8.9459 / 0.0857 | 8.9778 / 0.0779 |

The slow setup limit remains the lane 0 SRAM to context gate. The active
and 110 ps designs are hold-limited by `lane0.stream.total[7]` to
`lane0.packet_size[10]`. At 75 ps the limiting path moves to the
`lane1.stream.state[1]` self-loop after removing `hold7145`. Its
77.9 ps slack is only 2.9 ps above that trial's screening threshold.

Both trials resumed from the original first-route extraction and used
the existing incremental router. All retained instances stayed in place.
Each added one antenna diode, preserved all 82 primary clock route
records and passed OpenROAD routing, antenna, slew, capacitance and
fanout checks. The SDC commands matched the active build at every
corner. All 19 clock gates passed their enable checks. After accounting
for bypassed delays and excluding fillers, decaps and antenna diodes,
all remaining cell types and pin connections matched the active netlist.

These are engineering trials through extracted STA. Neither has been
promoted or run through standalone gate-level regression, final LVS,
Tiny Tapeout precheck or workload power characterization. The verified
[production layout](fifo-single.md) remains unchanged.

## Larger architectural opportunity

The best next RTL target is the four 32-bit configuration words per
lane in [packet_engine.v](../src/packet_engine.v). Only one of their
252 feedback repairs qualifies for either pruning trial. Of those
252, 232 protect single-mux paths, and 248 have a negative fast-corner
estimate after subtracting their own delay arc. Shared storage remains
valuable for the FIFOs, where [banking cost power](fifo-single.md).

A separate RTL experiment placed one integrated write gate per field
under the existing packet clock. Each gate opens for reset or an
uncancelled DECODE of its own command. The register samples zero on
reset and otherwise loads `arg[44:13]`. The prototype passed lint and
all 50 RTL tests. Tracing the mapped combinational inputs of D back to
sequential boundaries confirmed these changes.

| Synthesis result | Active | Field gates |
| --- | ---: | ---: |
| Configuration bits with a Q-to-own-D path | 256 | 0 |
| Chip-wide bits with a Q-to-own-D path | 1,772 | 1,516 |
| Flip-flops | 1,935 | 1,935 |
| Clock gates | 19 | 27 |
| Two-input mux cells | 867 | 614 |
| Mapped standard-cell area excluding SRAM, µm² | 255,318 | 252,418 |

The area estimate falls 1.14% before physical implementation. The 252
cells identify the current group at stake. The number recovered after
routing is unknown. The new clock branches and the shared argument bus
can create new inter-register hold and enable paths. This prototype has
no routed 60 MHz or power result. Evaluate it separately from pruning
and check reset, cancellation, configuration writes, clock skew, timing
and the complete power workload set before considering adoption.

## Evidence

Run `make hold-report` in WSL on the active layout to regenerate the
per-cell and per-corner inputs. The [field table](feedback-holds.csv)
lists the original fast-corner estimates in ps. The median excludes
the delay arcs of all repair cells on the reported path while keeping
the wire delays. The negative-slack count excludes only the assigned
cell's arc. The two removal columns count physical cells selected from
each original field.

The local study is under `.tools/feedback/`. The `first110` and
`first75b` directories contain the two routed runs. The `fields`
directory holds the RTL and synthesis experiment. The full per-cell
comparison is in `test/output/feedback/feedback_comparison.csv`.
The `*.audit` files contain extracted timing and the `holds-*`
directories contain the recomputed limiting paths. The selected cell
names are specific to this layout. Recompute the selection after any
change to synthesis, placement or timing repair.
