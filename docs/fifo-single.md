# Single-gate FIFO storage at 60 MHz

These results are the baseline for the [packet gate update](packet-gates.md).
The design in this study uses **one clock gate per FIFO**. It meets 60 MHz
at all three configured corners and draws less estimated power than the
[2-bank and 4-bank designs](fifo-banks.md) and the [per-word design](fifo-gating.md)
in every workload at every corner. Relative to the previous 2-bank default,
it saves an average of **2.81%** and adds **0.548 ns** of worst-case setup
margin. It needs 122 more hold cells.

The [indexed FIFO](../src/protocol_channel.v) clocks its 64 backing bits
only when writing the ring. The write pointer selects the one byte to
update. The first byte of an empty FIFO and a simultaneous replacement
of its only byte go directly to the front register. Both bypasses leave
the storage clock idle, as does clearing the queue. Each channel keeps
independent TX and RX gates. The host protocol, eight-byte capacity and
cycle timing are unchanged.

## Power comparison

Each percentage is the mean of the individual percentage changes, giving
each of the 15 workloads equal weight at each of three corners. For a
particular application, the workload and its duty cycle matter more than
the mean. For example, the typical pin guard saves 4.82% or 25.2 µW.
Dual USB TX saves 1.28% or 59.9 µW.

| Reference layout | Slow | Typical | Fast | All 45 cases | Cases with lower power |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2 banks per FIFO | −2.86% | −2.90% | −2.68% | **−2.81%** | 45/45 |
| 4 banks per FIFO | −3.09% | −3.12% | −2.84% | −3.02% | 45/45 |
| Per word | −7.86% | −8.11% | −7.40% | −7.79% | 45/45 |
| [Original single gate](clock-skew.md) | −0.33% | −0.22% | −0.14% | −0.23% | 43/45 |

The original single-gate reference used the same placed cells and first
detailed route, before selective pruning. Relative to that build, the two
increases were at the fast corner with both channels stopped (+0.500 µW)
and pin guard (+0.052 µW). Changes this small may be within modeling error.

### All workloads

The first three columns show estimated core power **in mW** for the new
layout. Parentheses show the change from two banks at the same corner.
The last three columns compare typical power with the other reference
layouts. The [full CSV](fifo-single-power.csv) includes the absolute
power, group breakdowns and total and clock power changes for every
layout and corner. A negative percentage means lower power.

| Workload | Slow | Typical | Fast | Typical vs. original single | Typical vs. four | Typical vs. per word |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Both stopped | 0.1987 (-0.74%) | 0.2569 (-0.74%) | 0.4262 (-0.73%) | -0.06% | -0.75% | -1.14% |
| TX wait | 0.4022 (-4.65%) | 0.5113 (-4.68%) | 0.7416 (-4.11%) | -0.13% | -4.59% | -13.53% |
| Pin guard | 0.3915 (-4.78%) | 0.4974 (-4.82%) | 0.7224 (-4.22%) | -0.10% | -4.70% | -13.86% |
| Capture | 0.8758 (-2.40%) | 1.1069 (-2.44%) | 1.4743 (-2.32%) | -0.22% | -4.83% | -7.78% |
| Deadline | 0.5272 (-4.22%) | 0.6667 (-4.29%) | 0.9324 (-3.91%) | -0.48% | -3.88% | -11.10% |
| Capture and deadline | 1.0133 (-2.42%) | 1.2778 (-2.47%) | 1.6863 (-2.38%) | -0.40% | -4.38% | -7.03% |
| PS/2 RX | 0.5162 (-4.25%) | 0.6525 (-4.32%) | 0.9146 (-3.92%) | -0.45% | -3.93% | -11.27% |
| Timed wait | 0.6763 (-3.46%) | 0.8558 (-3.51%) | 1.1660 (-3.26%) | -0.50% | -3.32% | -8.92% |
| UART TX | 0.6863 (-3.20%) | 0.8690 (-3.23%) | 1.1830 (-3.01%) | -0.19% | -2.91% | -9.47% |
| Pulse TX | 0.7125 (-2.99%) | 0.9011 (-3.02%) | 1.2228 (-2.83%) | -0.12% | -2.85% | -9.30% |
| SPI channel 0 | 0.6452 (-3.21%) | 0.8185 (-3.25%) | 1.1242 (-3.02%) | -0.19% | -3.77% | -9.24% |
| SPI channel 1 | 0.6518 (-2.34%) | 0.8258 (-2.38%) | 1.1336 (-2.18%) | -0.17% | -2.50% | -8.85% |
| Dual SPI | 0.8994 (-1.91%) | 1.1357 (-1.95%) | 1.5190 (-1.85%) | -0.20% | -2.45% | -6.84% |
| Dual USB data TX | 3.6669 (-1.26%) | 4.6054 (-1.28%) | 5.8001 (-1.31%) | -0.03% | -0.96% | -1.74% |
| Dual Ethernet TX | 3.7130 (-1.10%) | 4.6728 (-1.12%) | 5.9000 (-1.14%) | -0.08% | -0.99% | -1.66% |

### Where the power changes

The clock group averages 5.52% less power than in the 2-bank design.
The instance sums below are in µW at typical. Clock buffers and delay
stages include instances named `clkbuf_*` and `delaybuf_*`. The FIFO
rows cover all four queues. These groups account for only part of the
total core power.

| Workload and group | New single gate | Original single gate | 2 banks | 4 banks |
| --- | ---: | ---: | ---: | ---: |
| TX wait, clock buffers and delay stages | 275.064 | 275.736 | 296.245 | 288.201 |
| TX wait, FIFO gates | 3.779 | 3.779 | 7.591 | 15.064 |
| Dual SPI, clock buffers and delay stages | 401.166 | 402.071 | 425.191 | 414.223 |
| Dual SPI, FIFO gates | 3.857 | 3.859 | 7.682 | 15.151 |
| Dual SPI, FIFO backing flip-flops | 4.548 | 4.546 | 3.317 | 3.337 |
| Dual SPI, hold cells | 19.131 | 20.914 | 15.256 | 16.367 |

At dual SPI the backing flip-flops cost 1.23 µW more than two banks
because the whole array receives each storage pulse. The four FIFO gates
save 3.83 µW and the clock buffers and delay stages save another 24.03 µW.
Overall, dual SPI saves 22.58 µW. The two SPI lanes differ by 7.29 µW
at typical, with channel 1 higher. Each still beats its own 2-bank result.

OpenSTA used the final netlist, extracted parasitics and zero-delay
functional gate-level VCDs at 60 MHz. All 67,809 measured pins had VCD
activity annotations in all 45 reports. The benchmark windows match the
archived runs and omit configuration and FIFO prefill. The estimates
exclude board loads and delay-induced glitches. They are not silicon
measurements. The split arrays have different placement and clock trees,
so the comparisons include the effects of the complete routed layouts.

## Extracted timing

The 8 × 4 tile design uses two 256 × 64 SRAMs. The signoff period is
16.666 ns with 0.25 ns uncertainty, 20% I/O delays and 0.95/1.05 derates.
All values below are worst slack in ns. Setup and hold total negative
slack are zero at each corner. The enable columns cover all 19 clock gates.

| Logic corner | Setup | Hold | Enable setup | Enable hold |
| --- | ---: | ---: | ---: | ---: |
| Slow · 1.08 V · 125 °C | +1.484271 | +0.370281 | +1.484271 | +1.050499 |
| Typical · 1.20 V · 25 °C | +6.773303 | +0.252590 | +7.252615 | +0.542188 |
| Fast · 1.32 V · −40 °C | +8.944868 | +0.087823 | +10.599388 | +0.259370 |

The slow setup limit is the enable path from `lane0.sram/A_DOUT[1]`
to `lane0.context_gate`. The fast hold limit runs from
`lane0.stream.total[7]` to `lane0.packet_size[10]`. The fast SRAM view
uses −55 °C. All three IHP PVT combinations use the same nominal
extraction for this layout. Separate interconnect corners were not swept.

## Physical comparison

| Metric | New single gate | Original single gate | 2 banks | 4 banks | Per word |
| --- | ---: | ---: | ---: | ---: | ---: |
| Worst setup slack, ns | 1.484 | 1.033 | 0.937 | 2.124 | 1.602 |
| Worst hold slack, ps | 87.8 | 88.5 | 58.3 | 56.7 | 95.6 |
| Flip-flops clocked per backing write | 64 | 64 | 32 | 16 | 8 |
| Integrated clock gates | 19 | 19 | 23 | 31 | 47 |
| Clock buffers | 739 | 739 | 726 | 753 | 765 |
| Hold cells | 2,729 | 3,058 | 2,607 | 2,739 | 2,412 |
| All timing repair buffers | 5,211 | 5,540 | 5,157 | 5,288 | 4,862 |
| Standard cells | 22,519 | 22,848 | 22,830 | 23,213 | 22,159 |
| Final core utilization | 40.92% | 41.36% | 40.83% | 41.10% | 40.21% |
| Routed wire length, µm | 983,734 | 985,786 | 992,651 | 1,015,239 | 981,637 |
| Vias | 145,690 | 146,734 | 147,886 | 151,700 | 144,295 |

The table uses OpenROAD's final `design__instance__utilization`, including
the SRAMs. The Tiny Tapeout summary takes 28.361% from the earlier global
placement log. These figures measure different stages of the build.

Four banks retain the largest setup margin. Per-word gating uses the
fewest hold cells. The single-gate design has the lowest average power
and the shortest total routed wire length among these builds.

### Selective hold pruning

The [feedback investigation](feedback-holds.md) breaks down the 1,635
self-loop repairs and compares two rerouted pruning trials at 60 MHz.

The [selector](../scripts/select_holds.py) considered 2,130 local,
single-load hold cells. Of these, 549 passed individually. Combined
three-corner checks confirmed 329 removals with a minimum predicted
margin of 111.6 ps on the affected paths. The 110 ps selection threshold
applies only to those paths. Final signoff uses fresh extraction after
routing, with all timing arcs active.

This removed 10.76% of the original hold cells without adding new ones.
Of the 329 removed cells, 146 were inserted after CTS and 183 after global
routing. In the original timing reports, 138 of the removed cells protected
feedback paths, 125 protected other paths within one branch and 66
protected paths crossing branches. After rerouting,
the fast corner limits all 2,729 remaining hold cells. Their tightest
paths break down into 1,635 feedback, 607 other same-branch, 347 SRAM
input, 139 cross-branch and one clock-enable path. A cell's limiting
path can change after routing.

The [clock input step](../scripts/clock_input.tcl) retained the ×8 input
driver and ×2 downstream drivers. The [route checker](../scripts/hold_eco.py)
matched all 82 primary clock records, including 34 vias and five patches,
between the first detailed route and the final fixed clock. The check
covers pin identities, coordinates, layers and routing rules.

## Verification and reproduction

A fresh synthesis of each FIFO option reproduced its archived Yosys
netlist byte for byte. Replaying the updated clock step on each CTS
checkpoint also produced byte-identical ODB, DEF and netlist outputs.
To compare the single-gate designs on the same starting layout, we
resumed from the matching first detailed route, ran extraction, pruning
and incremental routing, then repeated final extraction and signoff.

The [FIFO sweep](../test/fifo_tb.v) checked all 264 legal combinations
of occupancy, read pointer and push/pop requests for each storage option.
Each run produced exactly 1,876 storage pulses over 6,400 clocks. All
three options passed the 50-test RTL suite and project lint. The final
single-gate netlist passed all 45 functional gate-level tests. All 102
tool and physical-flow tests passed. The [clock checker](../scripts/check_clocks.py)
traced every backing flip-flop to the correct one of four storage gates.

The routed design passed OpenROAD routing checks, antenna checks, Magic
overlap checks and Netgen LVS. Both rails were connected. No slew,
capacitance or fanout violations remained. An independent KLayout
comparison of the GDS and OASIS exports found matching geometry across
28 layers and matching instances and labels.

The LibreLane library lint step reported 18 missing supply pins on the
logical clock gate instances, nine each for VDD and VSS. The final
powered netlist connects VDD to VPWR and VSS to VGND on all 19 gates.
OpenROAD also reported unsupported LEF
enclosure rules. All 10 Tiny Tapeout prechecks passed, including full KLayout
SG13CMOS5L DRC. Standalone Magic DRC is disabled in this flow.

To rebuild in WSL with the [project setup](../README.md), keep
`FIFO_BANKS` undefined in [protocol_channel.v](../src/protocol_channel.v)
and run the following commands from the repository root.

```sh
make verify
make hold-report
make power
```

The final layout is in `tt_submission/`, the precheck report is in
`tt/precheck/reports/`, and the primary data tables are
`test/output/holds/hold_cells.csv` and `test/output/power/power.csv`.
Save these and `runs/wokwi/` before rebuilding the [split arrays](fifo-banks.md).
