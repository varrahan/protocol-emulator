# FIFO clock gating at 60 MHz

This study compares the two split FIFO designs. The current default
uses [one gate per FIFO and four configuration gates per lane](packet-gates.md).

Both split designs pass timing in all
three configured corners. The two-bank layout uses 383 fewer standard
cells and 132 fewer hold cells. Four banks provide an extra 1.188 ns of
slow-corner setup margin. Their estimated power is close enough that
the choice depends on workload.

| Result | Two banks | Four banks |
| --- | ---: | ---: |
| Worst setup slack | +0.937 ns | +2.124 ns |
| Worst hold slack | +58.3 ps | +56.7 ps |
| Mean power change from per-word gating | −5.15% | −4.95% |
| Lower power than per-word gating | 45 of 45 | 44 of 45 |
| Mean power change from the earlier single gate per FIFO | +2.67% | +2.89% |

## Power across all workloads

The means above give equal weight to each workload's percentage change
at each corner. Across the 45 comparisons, two banks average 0.21% less
power than four. Four banks draw less in 28 comparisons, including every
USB, Ethernet, UART and TX wait case. Two banks do better on capture,
combined capture and deadline, and every SPI case. Capture at typical
saves 28.6 µW with two banks. Four banks save 15.1 µW on typical USB.

The earlier [single-gate FIFO layout](clock-skew.md) remains the lowest
power in all 45 comparisons. That historical layout predates selective
pruning and has 3,058 hold cells. These measurements compare complete
physical builds, including differences in placement and clock distribution.

Each entry gives estimated core power in mW and the change from the
[per-word baseline](fifo-gating.md). Columns 2 and 4 denote banks per FIFO.
The [comparison CSV](fifo-banks-power.csv) has the unrounded results,
the two historical builds and a breakdown by power group. A negative
change means the first configuration in the column name draws less power.

| Workload | Slow, 2 | Slow, 4 | Typical, 2 | Typical, 4 | Fast, 2 | Fast, 4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Both stopped | 0.2001 (-0.03%) | 0.2005 (+0.16%) | 0.2589 (-0.40%) | 0.2589 (-0.40%) | 0.4294 (-0.40%) | 0.4291 (-0.46%) |
| TX wait | 0.4218 (-8.95%) | 0.4213 (-9.05%) | 0.5364 (-9.28%) | 0.5359 (-9.37%) | 0.7733 (-8.05%) | 0.7722 (-8.19%) |
| Pin guard | 0.4112 (-9.16%) | 0.4106 (-9.29%) | 0.5226 (-9.50%) | 0.5220 (-9.62%) | 0.7543 (-8.24%) | 0.7529 (-8.40%) |
| Capture | 0.8974 (-5.32%) | 0.9203 (-2.90%) | 1.1345 (-5.48%) | 1.1631 (-3.10%) | 1.5093 (-5.08%) | 1.5438 (-2.90%) |
| Deadline | 0.5505 (-6.81%) | 0.5482 (-7.20%) | 0.6966 (-7.11%) | 0.6936 (-7.51%) | 0.9703 (-6.34%) | 0.9659 (-6.76%) |
| Capture and deadline | 1.0385 (-4.52%) | 1.0597 (-2.57%) | 1.3101 (-4.67%) | 1.3363 (-2.77%) | 1.7274 (-4.35%) | 1.7589 (-2.61%) |
| PS/2 RX | 0.5392 (-6.96%) | 0.5370 (-7.34%) | 0.6820 (-7.26%) | 0.6792 (-7.64%) | 0.9519 (-6.47%) | 0.9478 (-6.87%) |
| Timed wait | 0.7006 (-5.37%) | 0.6990 (-5.58%) | 0.8869 (-5.60%) | 0.8851 (-5.79%) | 1.2053 (-5.12%) | 1.2026 (-5.33%) |
| UART TX | 0.7090 (-6.22%) | 0.7065 (-6.55%) | 0.8981 (-6.44%) | 0.8951 (-6.75%) | 1.2197 (-5.92%) | 1.2154 (-6.25%) |
| Pulse TX | 0.7345 (-6.25%) | 0.7330 (-6.43%) | 0.9292 (-6.47%) | 0.9276 (-6.63%) | 1.2584 (-5.96%) | 1.2557 (-6.16%) |
| SPI channel 0 | 0.6666 (-5.96%) | 0.6701 (-5.45%) | 0.8460 (-6.19%) | 0.8506 (-5.68%) | 1.1592 (-5.62%) | 1.1644 (-5.19%) |
| SPI channel 1 | 0.6674 (-6.40%) | 0.6681 (-6.31%) | 0.8459 (-6.62%) | 0.8470 (-6.51%) | 1.1589 (-6.04%) | 1.1596 (-5.98%) |
| Dual SPI | 0.9169 (-4.81%) | 0.9215 (-4.33%) | 1.1583 (-4.99%) | 1.1643 (-4.50%) | 1.5475 (-4.66%) | 1.5544 (-4.23%) |
| Dual USB data TX | 3.7136 (-0.42%) | 3.7018 (-0.74%) | 4.6653 (-0.46%) | 4.6502 (-0.79%) | 5.8770 (-0.41%) | 5.8570 (-0.75%) |
| Dual Ethernet TX | 3.7543 (-0.51%) | 3.7495 (-0.64%) | 4.7258 (-0.54%) | 4.7195 (-0.68%) | 5.9680 (-0.49%) | 5.9593 (-0.64%) |

The only increase against per-word gating is four banks at slow with
both channels stopped, +0.16%. The stopped differences are very small.
The two typical stopped results round to the same displayed value.

### Why the gate count alone does not predict power

Per-instance estimates below are in µW at typical. The FIFO gates and
storage rows include all four queues. The clock buffer rows sum the
instances named `clkbuf_*` and `delaybuf_*` across the design. These are
selected groups, so their sum is only part of total chip power.

| Workload and group | Two banks | Four banks | Per word |
| --- | ---: | ---: | ---: |
| TX wait · FIFO gates | 7.591 | 15.064 | 30.207 |
| TX wait · clock buffers and delay stages | 296.245 | 288.201 | 328.449 |
| Dual SPI · FIFO gates | 7.682 | 15.151 | 30.295 |
| Dual SPI · storage flip-flops | 3.317 | 3.337 | 4.252 |
| Dual SPI · clock buffers and delay stages | 425.191 | 414.223 | 457.249 |

When waiting for TX, the two-bank FIFO gates save 7.47 µW compared with
four banks. Their clock buffers and delay stages use 8.04 µW more.
This accounts for most of the small difference in the total TX wait
estimates. The three designs have different clock trees.

OpenSTA uses functional gate-level VCD activity with the corresponding
extraction and Liberty files. All measured pins were annotated in every
report, including 68,816 in the two-bank design and 69,806 with four.
The benchmarks omit configuration and FIFO prefill. They do not include
board loads or delay-induced glitches. These numbers are estimates and
do not establish a measurable silicon difference for close cases.

## Timing at 60 MHz

Both designs use the same 8 × 4 outline, two 256 × 64 SRAMs and a
16.666 ns constraint. Slack is in ns. Each row uses the final extracted
netlist. Gate columns give the worst enable check across all 23 or 31 gates.
Setup and hold total negative slack are zero in every row.

| Banks per FIFO | Logic corner | Setup | Hold | Gate setup | Gate hold |
| ---: | --- | ---: | ---: | ---: | ---: |
| 2 | Slow · 1.08 V · 125 °C | +0.936769 | +0.172653 | +2.409074 | +0.726076 |
| 4 | Slow · 1.08 V · 125 °C | +2.124393 | +0.085291 | +2.822400 | +0.772412 |
| 2 | Typical · 1.20 V · 25 °C | +6.912736 | +0.212931 | +7.826687 | +0.360669 |
| 4 | Typical · 1.20 V · 25 °C | +6.899217 | +0.263138 | +8.092631 | +0.391339 |
| 2 | Fast · 1.32 V · −40 °C | +8.981684 | +0.058273 | +10.930095 | +0.162338 |
| 4 | Fast · 1.32 V · −40 °C | +8.999082 | +0.056743 | +11.081645 | +0.177855 |

These are all three configured IHP PVT corners. The matching fast SRAM
library is at −55 °C. Each layout has its own nominal SPEF shared across
its three corners. Signoff retains the standard I/O delays, 0.25 ns
uncertainty and early and late derates.

The two-bank setup limit runs from `lane1.sram/A_DOUT[45]` to
`lane1.stream.tx[0]`. Four banks move that limit to
`lane0.sram/A_DOUT[3]` → `lane0.capture.threshold[3]`. At fast,
two banks are limited by `pin_sync[5]` → `lane1.capture.prev[1]` and
four by `pin_sync[3]` → `lane0.stream.phase[0]`.

## Physical implementation

The [FIFO RTL](../src/protocol_channel.v) uses the high write-pointer
bits to choose the active bank and the low bits to update just one byte.
The front register bypass, eight-byte capacity, host protocol and cycle
timing are unchanged. A bypassed byte generates no bank clock edge.

| Metric | Two banks | Four banks | [Per-word baseline](fifo-gating.md) |
| --- | ---: | ---: | ---: |
| Flip-flops clocked per backing write | 32 | 16 | 8 |
| Integrated clock gates across the chip | 23 | 31 | 47 |
| Clock buffers | 726 | 753 | 765 |
| Hold cells on first route | 2,937 | 3,120 | 2,734 |
| Removed by pruning | 336 | 385 | 322 |
| Added after extraction | 6 | 4 | 0 |
| Final hold cells | 2,607 | 2,739 | 2,412 |
| All timing repair buffers | 5,157 | 5,288 | 4,862 |
| Standard cells | 22,830 | 23,213 | 22,159 |
| Utilization | 40.83% | 41.10% | 40.21% |
| Routed wire length, µm | 992,651 | 1,015,239 | 981,637 |
| Vias | 147,886 | 151,700 | 144,295 |

Both alternatives save clock buffers relative to the per-word baseline.
Each needs more hold cells overall. [The clock tree hook](../scripts/clock_input.tcl)
uses the same ×8 primary buffer and ×2 downstream drivers. It identifies
the different SRAM, execution and context branches in each placement
before trimming 16 latency cells in each tree.

### Selective hold pruning and local repair

[The selector](../scripts/select_holds.py) screened 2,001 local candidates
with two banks and 2,161 with four. Of these, 477 and 666 passed individually.
Testing the delay removals together left 336 and 385 with at least 110 ps
of modeled margin on the affected paths. The zero-delay overlay is confined
to these probes. Final signoff uses fresh parasitics from each routed layout.

The first routes also exposed register inputs that were already too fast.
The two-bank worst hold path missed by 59.1 ps and the four-bank path
by 6.7 ps. [The repair pass](../scripts/prune_hold.tcl) checks register
inputs independently of the pruning candidates. It adds one local delay
at a dedicated data input below 50 ps of predicted hold slack with at least
1 ns of setup margin across the three corners. Neither repair moved any
retained cell during legalization.

Four banks also put a minimum-size NAND3 on the shared lane 0 SRAM
read-enable wire. One ×4 repeater brought the worst transition on that
input below the SRAM limit at each corner.

| A_REN transition in ns | Before repeater | Final | Limit |
| --- | ---: | ---: | ---: |
| Slow | 0.945033 | 0.111950 | 0.595200 |
| Typical | 0.581191 | 0.074217 | 0.476000 |
| Fast | 0.408454 | 0.051982 | 0.380000 |

### Preserving the primary route

The [route check](../scripts/hold_eco.py) compares the final clock to
the first detailed route **of that same placement**. It matched every
record, including all 75 vias and four patches among 250 records for two
banks, and 76 vias and four patches among 254 records for four banks.
The [antenna repair wrapper](../scripts/route_pruned.tcl) registers the
primary net for global routing resource accounting while keeping the wire
paths fixed. It restores the net flag before detailed routing resumes.

## Verification and reproduction

Both variants passed Verilator lint, 50 RTL tests, 45 functional tests
on the final gate netlist and all 10 Tiny Tapeout prechecks. The shared
software and physical design test suite passed all 99 tests. The RTL
tests check bank clock activity, bypass and pointer wraparound. The
[clock checker](../scripts/check_clocks.py) traced all 256 storage
flip-flops through the clock buffers to the expected gate in each layout.

Both layouts passed OpenROAD routing checks, KLayout SG13CMOS5L DRC,
LVS, Magic overlap checks and antenna checks. Both supply rails were
connected. No slew, capacitance or fanout violations remained. A separate
KLayout comparison found matching GDS and OASIS geometry across 28 layers,
with matching instances and labels. The standard flow uses KLayout for
full DRC and runs only the overlap check in Magic.

Each bank count was synthesized separately. For physical fixes we resumed
from that variant's checkpoints, then checked the final routed design.
Replaying the final SRAM repair rule on the two-bank checkpoint produced
identical ODB, DEF and netlist files.

To reproduce the comparison in WSL, run these commands from the project
root for each variant after the [project setup](../README.md).

```sh
make verify
make hold-report
make power
```

Save `runs/wokwi`, `tt_submission`, `tt/precheck/reports`,
`test/output/holds` and `test/output/power` before switching variants.
In [protocol_channel.v](../src/protocol_channel.v), uncomment the
`FIFO_BANKS` definition above `queue8` and set it to 2 or 4 before each
run. Leave it commented out to restore one gate per FIFO. This selects
the same bank count for TX and RX on both lanes.
The [power CSV](fifo-banks-power.csv) preserves both measurements alongside
the earlier one-gate and per-word builds.
