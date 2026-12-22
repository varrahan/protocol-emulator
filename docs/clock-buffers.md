# Why the clock tree grew from 739 to 811 buffers

**Keep the eight packet configuration gates and trim the branches that
switch most often.** In an isolated routed trial, removing two delay
stages and downsizing 111 drivers cut estimated power in **45 of 45**
workload and corner pairs. The mean reduction was **2.635%** for the
whole design and **5.053%** for OpenSTA's clock group. The trial met
60 MHz at all three configured corners and retained the 110 ps guard
on every endpoint affected by hold pruning.

For lower cell count, consolidating six configuration trees brings the
total to **763 buffers**. It saves a further 417.31 µm² of buffer area
and changes average power by just −0.011% relative to trim. Six cases
draw slightly more than trim alone. For a power goal, the two-stage
trim avoids 172 additional clock reconnections for essentially the
same savings. The 8 × 4 tile footprint is unchanged in every trial.

The [subsequent implementation](clock-trim.md) adopted the trim trial.
In this study, “active” and “current” refer to the 811-buffer baseline.

## Where the 72 buffers came from

The [active build](packet-gates.md) and its [predecessor](fifo-single.md)
both have 1,935 registers and two SRAMs. Adding eight integrated clock
gates moved 256 registers onto separate write clocks. Each parent packet
tree lost 128 register loads and gained four gate inputs. Across both
lanes, that takes the parent trees from 928 to 680 direct sinks. The
number of clock sinks in the whole design grew by just eight.

| Clock branch, both lanes | Before field gates | Active | Change |
| --- | ---: | ---: | ---: |
| Polynomial | 0 | 28 | +28 |
| Seed | 0 | 26 | +26 |
| Complement | 0 | 28 | +28 |
| Residue | 0 | 24 | +24 |
| Parent packet trees | 278 | 238 | −40 |
| Capture context | 102 | 110 | +8 |
| Sequencer timing | 22 | 24 | +2 |
| Always on | 37 | 38 | +1 |
| Shared core | 66 | 63 | −3 |
| Loader | 64 | 62 | −2 |
| Execution, FIFO, watchdog and count | 170 | 170 | 0 |
| **Clock buffers** | **739** | **811** | **+72** |

The eight 32-bit trees each use eight ×2 leaf buffers driving four
registers apiece, plus three to seven ×2 internal buffers. That makes
**106 new buffers**, offset by 40 fewer on the parent trees. This
accounts for 66 of the extra 72. Placement and tree changes on other
branches account for the remaining six. Gates need separate output
trees so that writing one word leaves the others quiet.

For example, OpenROAD split the lane 0 polynomial bank into regions of
16, then eight, then four sinks. Changing the global sink clustering
size from seven to eight or nine produced byte-identical DEF and netlist
files after the existing clock adjustment in both trials. Those runs
started from the same pre-CTS placement with 75 µm buffer spacing. The
log reported an effective limit of eight for both settings. Neither
changed how the H-tree terminated.

| Final routed class | Before | Active | Change |
| --- | ---: | ---: | ---: |
| Internal distribution | 227 | 283 | +56 |
| Leaf drivers | 432 | 445 | +13 |
| Delay balancing | 75 | 71 | −4 |
| Dummy buffers | 5 | 12 | +7 |
| **Total buffers** | **739** | **811** | **+72** |
| Dummy inverters, counted separately | 158 | 136 | −22 |

The combined count of clock buffers and inverters increased by 50.
Both layouts use one ×8 primary driver and ×2 for all other clock
buffers. The [inventory script](../scripts/clock_inventory.py) walks
the routed DEF back to the nearest gate or input pin and checks the
counts against OpenROAD. Each gate input belongs to its upstream tree.

```sh
python scripts/clock_inventory.py runs/wokwi
```

## Which branches cost power

These estimates sum clock buffer instances and dummy loads by branch
at 1.20 V and 25 °C. Gate cells, registers and SRAMs are separate.
The last column includes the entire design.

| Workload | Branch | Before, µW | Active, µW | Whole-chip change, µW |
| --- | --- | ---: | ---: | ---: |
| Stopped | Always on | 92.119 | 94.932 | +2.818 |
| TX wait | Shared core | 183.198 | 181.416 | +1.796 |
| Capture with deadline | Capture context | 164.061 | 175.447 | +18.253 |
| Dual SPI | Sequencer timing | 82.594 | 88.555 | +6.790 |
| Dual USB data TX | Parent packet | 1,022.526 | 868.094 | −947.166 |
| Dual Ethernet TX | Parent packet | 997.816 | 847.116 | −922.239 |

All 106 field buffers together draw **0.043 to 0.132 µW** across these
six windows. They switch only when their word is written. The existing
bench measures operation after program loading. A configuration-heavy
workload could yield different results.

With both channels stopped, the always-on branch accounts for 2.813 µW
of the 2.818 µW increase. Its 20 serial balancing stages alone consume
32.926 µW. During TX wait, balancing stages under the shared core gate
add another 92.348 µW. These light loads switch every enabled clock
cycle, so reducing their input capacitance benefits many workloads.
Changing the delay of an entire branch also changes clock arrival
relative to SRAMs and neighboring gates.

## Experiments and rejection criteria

A first OpenSTA screen reused the active parasitics to rank candidates.
Downsizing 797 drivers to ×1 gave negative hold slack at every corner,
as low as −121.7 ps. Downsizing only the 445 leaves kept positive global
slack but left just 100.3 ps on a protected endpoint. These two estimates
were used only for screening.

The routed trials started from the same post-pruning, pre-fill database.
Each used incremental routing, detailed routing, fresh extraction and
propagated-clock STA. The ×8 input driver and the two direct connections
to the primary clock pin stayed in place. A second check enforces the
existing 110 ps hold margin on the 374 timed destinations affected by
hold pruning. It is stricter than basic hold closure on those pins.

| Routed trial | Buffers | ×1 | Worst setup, ns | Worst hold, ps | Pruned minimum, ps | Mean power change | Guard |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Active | 811 | 0 | 1.863 | 100.846 | 113.602 | — | Pass |
| Chains only | 809 | 29 | 1.865 | 74.066 | 113.601 | −2.050% | Pass |
| Chains and all eight fields | 743 | 29 | 1.865 | 73.935 | 91.825 | −2.063% | Fail |
| Selected drivers, no bypass | 811 | 114 | 1.865 | 82.200 | 109.044 | −2.432% | Fail |
| Selected and seven fields | 755 | 114 | 1.866 | 82.200 | 102.231 | −2.442% | Fail |
| **Trim** | **809** | **111** | **1.865** | **77.074** | **113.601** | **−2.635%** | **Pass** |
| Trim and six fields | 763 | 111 | 1.865 | 77.336 | 113.601 | −2.646% | Pass |

The 743-buffer trial reduced clock latency on the lane 1 seed bank.
Paths from seed bits 6, 12 and 7 to the corresponding CRC bits fell
to 91.825, 96.482 and 108.435 ps at fast PVT. Preserving that bank
exposed a 102.231 ps path from complement bit 6 to CRC bit 6. Both
trees are left intact in the six-bank trial. The 114-driver trials
also affected a short capture path. Retaining its ×2 leaf restored
the guard in the finalists.
These guard failures explain why simply minimizing buffer count is
risky even when all global setup and hold slacks are positive.

### Selective resizing and trimming

1. Bypass one single-load balancing stage on each of the always-on and
   shared core branches, then change 17 and 12 remaining stages respectively
   to ×1. This is the **chains** trial.
2. Also downsize 63 capture context, eight watchdog and 11 sequencer
   timing leaves. This is the **trim** trial. Keep the five sequencer
   leaves that feed pruned destinations with less than 150 ps of baseline
   fast-corner slack at ×2. Keep the capture driver of
   `lane0.capture.measuring` at ×2 as well. Its hold margin from
   `lane0.capture.level` increased from 109.044 to 145.384 ps between
   the failed sizing trial and the final trim trial.
3. For the **six** trial, also consolidate six field trees. Each keeps
   one ×2 root feeding four ×2 drivers. Each driver serves eight nearby
   registers grouped by existing subtrees or adjacent leaf pairs. This
   saves 46 buffers with 172 clock input changes. Keep both the seed
   and complement trees in lane 1 intact. No gate is shared across words.

The [edit list](clock-buffers-eco.csv) records the two bypasses, 111
resizes and optional six-bank changes against this specific routed
layout. The six-bank trial includes all the trim rows. Instance names
depend on placement and CTS. The active DEF SHA-256 is
`6021bce779d267c88beee0ae573a0418dc3ffe0eb5af04d7f36b1eb7ed5f7156`.

### Extracted 60 MHz timing

| Layout | Corner | Setup, ns | Hold, ps | Pruned minimum, ps |
| --- | --- | ---: | ---: | ---: |
| Active | Slow | 1.863482 | 199.836 | 622.110 |
| Trim | Slow | 1.864860 | 250.414 | 622.110 |
| Six | Slow | 1.865089 | 253.384 | 622.110 |
| Active | Typical | 6.732178 | 272.758 | 297.022 |
| Trim | Typical | 6.726432 | 262.005 | 296.859 |
| Six | Typical | 6.729172 | 262.303 | 295.825 |
| Active | Fast | 8.930784 | 100.846 | 113.602 |
| Trim | Fast | 8.926883 | 77.074 | 113.601 |
| Six | Fast | 8.928654 | 77.336 | 113.601 |

The same 16.666 ns period, 250 ps uncertainty, 20% I/O delays and
0.95/1.05 derates apply to each run. The project uses nominal extracted
interconnect at three PVT corners. Slow is 1.08 V and 125 °C, typical is
1.20 V and 25 °C, and fast is 1.32 V and −40 °C with the −55 °C SRAM
view. Other interconnect corners were outside this study.

For both finalists, the slow setup path is still `lane1.sram/A_DOUT[46]`
to `lane1.rx_used[2]`. The fast hold path now goes from `host_sync[6]`
to `lane0.nibbles[0]`. That destination is outside the pruned set.
This is the principal timing cost. The minimum protected margin is
only 3.601 ps above the guard, essentially unchanged from the active
layout. Any new placement or clock adjustment warrants a fresh check.

Both finalists had zero total negative slack and no reported slew,
capacitance, fanout, detailed routing or antenna violations. All 27 integrated gates passed
enable setup and hold at each corner. The smallest gate setup and hold
slacks were 2.2742 ns and 163.5 ps across the two trials. Both kept
all 56 primary route records, all 2,443 hold cells and the locations
and clock sources of all 1,964 sinks. A structural comparison matched
21,308 non-clock-tree instances and their connections after tracing
each clock input to its source gate or pin.

## Power across all workloads

The table shows the trim trial in mW, with total power changes relative
to the active 811-buffer layout at the same corner. The [power CSV](clock-buffers-power.csv)
includes both baselines and all six trials in the comparison table.
Its column prefixes are `before_fields`, `current`, `chains`, `all_fields`,
`selected`, `seven_fields`, `trim` and `six`. Percentage columns use
`current` as the reference. Negative values indicate savings.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Both stopped | 0.1924 (-4.03%) | 0.2495 (-3.96%) | 0.4174 (-3.04%) |
| TX wait | 0.3895 (-3.42%) | 0.4955 (-3.43%) | 0.7221 (-3.01%) |
| Pin guard | 0.3790 (-3.51%) | 0.4818 (-3.53%) | 0.7032 (-3.09%) |
| Capture | 0.8569 (-3.37%) | 1.0824 (-3.45%) | 1.4479 (-2.98%) |
| Deadline | 0.5135 (-3.40%) | 0.6504 (-3.32%) | 0.9133 (-2.90%) |
| Capture and deadline | 0.9933 (-3.33%) | 1.2527 (-3.35%) | 1.6601 (-2.89%) |
| PS/2 RX | 0.5026 (-3.39%) | 0.6364 (-3.32%) | 0.8956 (-2.91%) |
| Timed wait | 0.6653 (-2.84%) | 0.8418 (-2.91%) | 1.1505 (-2.58%) |
| UART TX | 0.6727 (-2.83%) | 0.8520 (-2.87%) | 1.1636 (-2.56%) |
| Pulse TX | 0.6982 (-2.73%) | 0.8832 (-2.78%) | 1.2022 (-2.48%) |
| SPI channel 0 | 0.6344 (-2.55%) | 0.8050 (-2.60%) | 1.1086 (-2.33%) |
| SPI channel 1 | 0.6350 (-2.60%) | 0.8046 (-2.64%) | 1.1080 (-2.36%) |
| Dual SPI | 0.8846 (-2.19%) | 1.1169 (-2.24%) | 1.4973 (-2.02%) |
| Dual USB data TX | 2.9009 (-0.47%) | 3.6406 (-0.48%) | 4.6122 (-0.48%) |
| Dual Ethernet TX | 2.9667 (-0.46%) | 3.7330 (-0.47%) | 4.7430 (-0.47%) |

The 45-case mean gives each percentage equal weight. For an equal
amount of time in each workload, average power changes as follows.

| Corner | Active, mW | Trim, mW | Change | Six, mW | Change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow | 0.944005 | 0.925671 | −1.94% | 0.925568 | −1.95% |
| Typical | 1.191811 | 1.168380 | −1.97% | 1.168326 | −1.97% |
| Fast | 1.584773 | 1.556331 | −1.79% | 1.556320 | −1.80% |

Both finalists also beat the older 739-buffer design in all 45 cases.
At typical PVT the trim trial reduced the always-on delay stages from
32.926 to 22.636 µW, shared core delay stages during TX wait from
92.348 to 85.068 µW, and capture context buffers during capture with
a deadline from 175.447 to 158.800 µW. The [branch power CSV](clock-buffers-branches.csv)
contains six typical-corner probes. The `tree` row sums the disjoint
branches from `PIN` through `fields`. The `always_delay`, `core_delay`
and `dummy` rows are subsets. The `chip` row gives the full design total.

The [power bench](../test/power_tb.v) ran identical programs, input counts
and durations on each routed netlist. OpenSTA used each layout's own
functional gate-level VCD, extracted parasitics and corner libraries.
All 45 reports per layout had zero unannotated pins. The active, trim
and six-bank layouts had 67,312, 67,308 and 67,216 annotated pins
respectively. These estimates exclude delay-induced glitches, external
transceivers and board power. The tiny differences between the two
finalists are too small to rely on in silicon.

## Verification boundary

Both finalists passed all 46 gate-level tests, including the field clock
test, USB HID and Ethernet reception. The six simulation groups for each
candidate used the same final netlist, verified by SHA-256. Five internal
clock activity tests run only at RTL and are outside this gate-level suite.

The routed experiments ended at extracted timing with separate simulation
and power reports. The [implementation and signoff report](clock-trim.md)
covers the subsequent flow changes and verification of the trim variant.
