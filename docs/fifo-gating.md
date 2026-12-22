# FIFO word gating and selective hold pruning at 60 MHz

This is the per-word baseline for the [two-bank and four-bank comparison](fifo-banks.md).

The 8 × 4 build meets 60 MHz with **2,412 hold repairs**, down 646
(21.1%). Worst setup margin improved by 0.570 ns and worst hold
margin by 7.1 ps. **Power increased in all 45 workload and corner
comparisons** against the [previous verified layout](clock-skew.md).
Use the previous layout for a power-first comparison.

## Extracted timing at 60 MHz

The constraint is 16.666 ns with 0.25 ns clock uncertainty and the standard
early and late timing derates. Slack in ns comes from a fresh extraction
after the second detailed route. Gate values are minima over all 47
enable pins. All three corners have zero setup and hold total negative slack.

| Logic corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | +1.602496 | +0.151320 | +2.237854 | +0.706598 |
| Typical, 1.20 V, 25 °C | +6.862771 | +0.278350 | +7.721479 | +0.344638 |
| Fast, 1.32 V, −40 °C | +9.026621 | +0.095559 | +10.844499 | +0.136688 |

These are all three configured IHP corners. They share one nominal SPEF.
The fast SRAM library is characterized at −55 °C. The slow setup limit
runs from `lane0.sram/A_DOUT[41]` to `lane0.count[2]`. The tightest hold
path is between `lane1.stream.gaps[1]` and `lane1.stream.gaps[5]` at fast.
The tightest clock-gate hold check is on `lane0.rxq.word[0].store_gate`.

Slow hold slack decreased from +369.2 to +151.3 ps on this build.
The new limiting slow path goes from `uio_in[5]` to `pin_meta[5]`.
Rising-edge sink spread increased from 0.844 to 0.943 ns at slow, from
0.538 to 0.605 ns at typical and from 0.361 to 0.408 ns at fast.
The primary clock lock protects the first route of the new placement.
The earlier layout has a different clock tree.

## Layout and hold repairs

| Metric | [Previous layout](clock-skew.md) | Word gates before pruning | Final |
| --- | ---: | ---: | ---: |
| Integrated clock gates | 19 | 47 | 47 |
| Clock buffers | 739 | 765 | 765 |
| Hold delay cells | 3,058 | 2,734 | 2,412 |
| All timing repair buffers | 5,540 | 5,184 | 4,862 |
| Standard cells | 22,848 | 22,481 | 22,159 |
| Utilization | 41.36% | 40.64% | 40.21% |
| Routed wire length, µm | 985,786 | 984,058 | 981,637 |
| Vias | 146,734 | 145,277 | 144,295 |
| Worst setup slack, ns | +1.032539 | +1.604239 | +1.602496 |
| Worst hold slack, ns | +0.088489 | +0.096691 | +0.095559 |

The new placement and clock tree account for 324 fewer holds. Pruning
removed another 322. Of 1,791 local candidates, 455 passed the individual
test. Masking all 455 delay arcs together produced **−66.3 ps** fast hold
slack. Rejecting 133 left 322 whose estimated path slack stayed above
110 ps. The final route preserved all 33 primary clock route records,
including 11 vias and one metal patch.

The final inventory assigns each cell to its tightest path. Feedback
accounts for 1,314 cells, other registers behind the same gate for 591,
SRAM inputs for 332, different clock branches for 145, gate enables for
25 and input ports for five. The fast corner limits 2,407 cells. The five
input repairs are limited at slow.

## Power across all workloads

Each entry shows final core power in mW and its change from the previous
verified layout. The [comparison CSV](fifo-gating-power.csv) gives all
three layouts and separates clock, sequential, combinational, macro,
internal, switching and leakage power. The first four are cell groups.
The last three are a different breakdown of total power.

The unweighted mean of the 45 percentage changes is **+8.365%**.
The 15-workload averages are +8.34% slow, +8.77% typical and +7.98% fast.
An application's time in each state determines its actual energy cost.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Both stopped | 0.2002 (+0.36%) | 0.2599 (+1.10%) | 0.4311 (+1.26%) |
| TX wait | 0.4632 (+14.83%) | 0.5913 (+15.49%) | 0.8410 (+13.40%) |
| Pin guard | 0.4526 (+15.28%) | 0.5775 (+15.97%) | 0.8220 (+13.79%) |
| Capture | 0.9477 (+7.89%) | 1.2003 (+8.21%) | 1.5900 (+7.68%) |
| Deadline | 0.5907 (+11.36%) | 0.7499 (+11.94%) | 1.0359 (+10.70%) |
| Capture and deadline | 1.0876 (+6.83%) | 1.3744 (+7.13%) | 1.8060 (+6.73%) |
| PS/2 RX | 0.5795 (+11.62%) | 0.7354 (+12.20%) | 1.0177 (+10.91%) |
| Timed wait | 0.7403 (+8.81%) | 0.9395 (+9.24%) | 1.2703 (+8.49%) |
| UART TX | 0.7560 (+9.85%) | 0.9599 (+10.25%) | 1.2964 (+9.47%) |
| Pulse TX | 0.7834 (+9.71%) | 0.9935 (+10.11%) | 1.3382 (+9.37%) |
| SPI channel 0 | 0.7088 (+9.53%) | 0.9018 (+9.97%) | 1.2282 (+9.12%) |
| SPI channel 1 | 0.7131 (+9.11%) | 0.9059 (+9.52%) | 1.2333 (+8.70%) |
| Dual SPI | 0.9632 (+6.81%) | 1.2191 (+7.13%) | 1.6231 (+6.70%) |
| Dual USB data TX | 3.7294 (+1.65%) | 4.6871 (+1.74%) | 5.9014 (+1.73%) |
| Dual Ethernet TX | 3.7734 (+1.53%) | 4.7516 (+1.61%) | 5.9976 (+1.59%) |

Isolating the pruning and rerouting step from the earlier FIFO and tree
changes, 44 of 45 estimates decreased. The mean change was −0.22%.
Fast stopped power increased by 0.05% in that step. The three builds
separate the routing step from the combined FIFO, placement and CTS
changes. They do not isolate the effect of each placement decision.

The same 15 gate-level VCD workloads ran at 60 MHz with the matching
SPEF and corner libraries. OpenSTA annotated every reported activity pin
in each measurement, covering 68,467 pins on the previous layout, 67,375
before pruning and 66,731 on the final layout. These are estimates of
core power. Board loads, pads, external pull-ups and delay-induced
glitches are outside the model.

### Where the power went

The figures below sum OpenSTA per-instance power in µW at the typical
corner. The two repeated simulations reproduced the original total power
reports. Both use identical measurement windows for the two layouts.
The buffer rows group the instances named `clkbuf_*` and `delaybuf_*`.

| Cell group | TX wait before | TX wait final | Dual SPI before | Dual SPI final |
| --- | ---: | ---: | ---: | ---: |
| FIFO storage, 256 flip-flops | 0.382 | 0.469 | 4.546 | 4.252 |
| FIFO clock gates | 3.779 | 30.207 | 3.859 | 30.295 |
| CTS clock buffers | 138.995 | 171.024 | 265.335 | 299.830 |
| CTS delay buffers | 136.741 | 157.425 | 136.736 | 157.419 |
| Hold delay cells | 3.362 | 2.840 | 20.914 | 22.398 |

During a TX wait there are no FIFO writes. The 32 gate inputs still see
the active parent clock. The extra gates cost 26.43 µW, and the two
CTS groups together cost 52.71 µW more. During dual SPI the narrower
writes save just 0.29 µW in FIFO flip-flops. The benchmark excludes FIFO
prefill and measures relatively infrequent writes. It does not establish
the break-even point for a sustained high write rate.

For a power-first revision, the next comparison should keep selective
pruning and primary route preservation with a coarser FIFO gate. That
configuration needs its own placement, clock characterization and signoff.

## How the layout changed

The four eight-byte FIFOs now use [one integrated gate per backing word](../src/protocol_channel.v).
When a byte needs storage, eight data flip-flops receive a clock edge.
The other 56 in that FIFO stay idle. A push that fills an empty queue
goes directly into the front register. Pointer, count and front-register
timing stay on the existing execution clock. The external protocol,
capacity, two SRAMs and 8 × 4 allocation are unchanged.

The 32 word gates replace four array gates, bringing the design from
19 to 47 integrated gates. The new placement put both SRAMs behind one
clock driver. [The CTS hook](../scripts/clock_input.tcl) advances that
shared branch once, adjusts the context, loader and always-on delays,
and checks that the branches still match before removing cells.
The primary buffer is ×8 and the other clock buffers are ×2.

## How the pruning works

1. [LibreLane](../librelane_plugin_hold.py) extracts the first detailed
   route with OpenRCX. [OpenSTA](../scripts/hold_paths.tcl) reports the
   tightest hold path through each repair cell at each configured corner.
2. [The selector](../scripts/select_holds.py) considers automatic, single-load
   data delays driving a cell within 35 µm of Manhattan distance. It skips
   gate-enable and SRAM endpoint paths, ports, heavily loaded inputs and
   the manually added transmit delay. It requires at least 110 ps of predicted
   slack after subtracting the cell arc at every corner.
3. A disposable STA run sets all candidate arcs to zero together. This catches
   cells that would spend the same slack twice. A second run validates
   the surviving set. The guard applies to each selected cell's modeled
   path. The eventual minimum across *all* paths can be smaller.
4. [OpenDB](../scripts/prune_hold.tcl) fixes the primary clock in both the net
   and individual wire records, reconnects the loads and discards the affected
   data wires. Incremental global routing regenerates the affected guides
   before detailed routing. The router can adjust neighboring data wires.
5. [The layout check](../scripts/hold_eco.py) compares every primary-clock
   segment, via, extension and patch against the first DEF, alongside
   the clock loads and routing rule. It verifies the exact set of removed
   cells. Final timing uses a new extraction of the actual routed design
   with the original signoff constraints. No zero-delay overlay is used
   for signoff, simulation or power.

The [earlier hold study](hold-repair.md) used the previous clock tree.
Its exploratory cell list does not apply to this build. Each hardening run
selects cells from its own first route.

## Verification and reproduction

- All 99 software and physical-flow tests, 50 RTL tests and 45 routed
  functional tests passed. The five RTL-only tests monitor internal
  clock activity. Gate simulation uses functional cells without SDF.
- Extracted STA passed all three PVT corners and the separate checks
  at every integrated clock gate. There were zero routing, antenna,
  slew, capacitance, fanout, illegal-overlap and LVS violations. Final
  rail analysis confirmed connectivity on both VPWR and VGND.
- All ten Tiny Tapeout prechecks passed, including KLayout SG13CMOS5L
  DRC. The configured flow uses Magic for extraction and overlap checks.
  Its separate Magic DRC step is disabled.

In WSL with the project environment active, use `make verify` for a fresh
build and checks, followed by `make hold-report` and `make power`. Save the
old power CSV before rebuilding to compare revisions. The measured run
resumed from its first detailed-route checkpoint, then from the extracted
timing checkpoint for stream-out and final checks.

The selection and corner probes are in the `*-project-prunehold/` directory
under `runs/wokwi/`. Inspect `selection.csv` for the estimates and
`selected.txt` for the exact removal list. The final path inventory is
`test/output/holds/hold_cells.csv`. Workload reports are under
`test/output/power/`. For per-instance attribution, run OpenSTA's
`report_power -instances [get_cells *] -digits 8` in the same session as
the workload power report while its VCD is loaded.
