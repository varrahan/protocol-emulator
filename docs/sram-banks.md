# Independent SRAM bank clocks at 60 MHz

The 8 × 4 design passes **60 MHz at all three configured IHP PVT
corners**. The [prior layout](packet-banks.md) used a 256 × 64
macro per channel. This revision uses two independently clocked
256 × 32 macros per channel. Total storage remains 4 KiB. Worst
setup improves from 1.271 to 1.935 ns, while worst hold falls from
68.8 to 67.3 ps. Core utilization including the SRAMs rises by 1.15
percentage points.

The [paired power audit](sram-power-audit.md) supersedes the initial
power estimates below. The split layout lowers estimated core power
in **50 of 51 cases**, including all 48 running workload and corner
combinations. The mean falls 2.40% at typical PVT and 2.49% over all
three corners. With both lanes stopped at slow PVT it rises 0.4304 µW.
See the [audited CSV](sram-power-audit.csv) and
[extracted timing](#final-extracted-timing).

## Memory organization

Each [channel](../src/protocol_channel.v) has its own 2 KiB store.
Both lanes can fetch a 64-bit instruction on the same edge. The four
IHP `RM_IHPSG13_1P_256x32_c2_bm_bist` macros form two pairs, with
one single-port row address per pair. Instruction encoding, read latency,
the 11-bit packet byte address and the host interface stay unchanged.

| Operation on one lane | Low bank clock | High bank clock |
| --- | --- | --- |
| Program row write or instruction fetch | Pulse | Pulse |
| Packet read or write, bytes 0–3 of a row | Pulse | Off |
| Packet read or write, bytes 4–7 of a row | Off | Pulse |
| Held instruction, waiting without an access, or stopped | Off | Off |

For packet traffic, bits 10–3 select the row, bit 2 selects the bank and
bits 1–0 select the byte. The packet engine registers the byte selector
with the request. The inactive half retains its last output. A full
fetch restores both halves before instruction decode resumes.
See [SRAM bank clocks](architecture.md#sram-bank-clocks).

Each bank uses a latched IHP clock gate below the shared core gate.
MEN is tied high. WEN and REN are complementary, so every bank edge
performs an access. The rails remain connected, including during waits.
This saves switching energy while preserving the contents. All four
banks still contribute leakage.

## Clock tree and hold repair

The [clock plan](../scripts/clock_trim.py) keeps the ×8 primary driver
and protects the route from the clock pin. It bypasses stage 5 on the
always-on register branch, stages 5 and 10 on the shared core register
branch, and stage 5 on each packet parent branch. Stage numbers start at
one at the source. The second always-on bypass in the previous design
would have advanced host write data relative to the SRAM clock. On the
split design, keeping that stage improved the early fast-corner hold
estimate at `lane0.sram_lo/A_DIN[0]` from 30 to 71 ps. These figures
come from global-route previews.

[Hold selection](../scripts/select_holds.py) excludes paths reaching
SRAMs or clock gates and permits at most one removal per destination.
The individual and combined screens require 110 ps, with 10 ps extra
for direct register loads. The clock-change preview requires 140 ps.
It applies the intended cell sizes and approximates the bypasses using
zero-delay arcs in a temporary STA run. The [repair step](../scripts/prune_hold.tcl)
screens register inputs and 296 SRAM inputs across the original and
preview trees at all three corners. Below 75 ps it requires a local
delay on a single-load net with at least 1 ns setup margin, or stops
for review. The final check uses the extracted layout and original
libraries without preview overrides. The 110 ps requirement applies to
destinations downstream of removals.

The first detailed route exceeded clock slew limits at `lane0.sram_lo`
and `lane1.sram_hi`. It also exceeded the 64 fF output limit at
`lane1.sram_lo/A_DOUT[22]`, reaching 67.95 fF. The repair step uses
unmodified extracted electrical checks to pick these nets. It inserted
two ×2 buffers near the clock gates and one ×2 buffer at the read port.
Only the added cells were legalized. The two shorter bank clocks remain
direct connections. After rerouting, the [clock plan](../scripts/clock_trim.py)
bypassed five balancing buffers and reduced 505 ×2 buffers to ×1.
They include register-only leaves with up to seven loads. The primary
clock retained all 70 route records.

Of 2,858 initial delay cells, 323 were removed and 28 local delays
were added, 17 at SRAM write-data inputs and 11 at register inputs.
There are 2,563 dedicated hold delays and four further buffers named
by hold repair. The [path report](../scripts/hold_report.py) attributes
all 2,567 repairs to their tightest path. At fast PVT, 1,220 are on
feedback paths, 512 between clock branches, 454 within a branch and
381 on SRAM inputs. All 323 removals have timed endpoints. The fanout
walk found 337 timed endpoints and one unused output.

## Final extracted timing

The period is **16.666 ns** with 250 ps clock uncertainty, 20% I/O
delays and early/late derates of 0.95/1.05. All resolved constraints
match the previous run. These are the three configured IHP library
pairs with **nominal extracted interconnect**. The fast SRAM view is
at −55 °C. No independent minimum or maximum RC sweep is included.

| Logic corner | Setup, ns | Hold, ps | Gate setup, ns | Gate hold, ps | Pruned minimum, ps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 1.935286 | 198.887 | 2.2474 | 1103.1 | 626.736 |
| Typical, 1.20 V, 25 °C | 6.479661 | 239.690 | 7.6818 | 594.4 | 306.306 |
| Fast, 1.32 V, −40 °C | 8.756113 | 67.264 | 10.8355 | 296.5 | 127.682 |

Setup and hold TNS are zero. Each of the 39 gates passes both enable
checks at each corner. The slow setup path starts on
`lane0.sram_lo/A_DOUT[8]` and ends at `lane0.stream.tx_head[6]`.
The fast hold path runs from `pin_sync[1]` to `lane0.stream.problem[2]`,
outside the pruned set.

A separate OpenSTA pass checked all 296 functional SRAM inputs
and the four SRAM gates. Minimum margins at those pins were as follows.

| Corner | SRAM setup, ns | SRAM hold, ps | Bank gate setup, ns | Bank gate hold, ps |
| --- | ---: | ---: | ---: | ---: |
| Slow | 3.996291 | 557.533 | 3.588857 | 1333.159 |
| Typical | 8.783531 | 287.004 | 8.559186 | 737.241 |
| Fast | 11.509876 | 135.798 | 11.391679 | 396.821 |

## Layout comparison

The four FS macros occupy the bottom of the same 1,724.16 × 710.64 µm
outline. Their lower-left x coordinates are 14.60, 441.72, 868.84 and
1,295.96 µm at y = 3.78 µm. The [routing abstract](../scripts/sram_lef.py)
checks the PDK geometry before opening Metal4 slots between pins on the
shared supply. The PDK GDS and original Liberty views are unchanged.

The [power pin export step](../odb_power_ports.py) keeps two 0.52 µm
channel repair rails internal. The original LEF exposed them as supply
ports, below the Tiny Tapeout 2.10 µm minimum. The final LEF covers
both with Metal4 routing obstructions. It exposes 77 VPWR and 74 VGND
straps between 2.10 and 2.81 µm wide. A GDS comparison verified that
only the two pin markers and supply label positions changed. The
metal, vias, placement, routes and both supply connections are intact.
The re-extracted SPEF and constraints agree apart from timestamps.
All 51 power reports reproduced byte for byte on the final export.

| Metric | Two 256 × 64 | Four 256 × 32 |
| --- | ---: | ---: |
| Clock gates | 35 | 39 |
| Registers | 1,935 | 1,935 |
| Clock buffers | 848 | 850 |
| Dedicated hold delays | 2,552 | 2,563 |
| Timing repair buffers | 4,981 | 5,041 |
| Standard cells | 22,119 | 22,331 |
| Standard cell area, µm² | 299,009 | 301,325 |
| SRAM area, µm² | 186,361 | 197,954 |
| Core utilization | 40.17% | 41.33% |
| Routed wire length, µm | 991,122 | 1,017,328 |
| Routed vias | 144,077 | 144,126 |
| Traced SRAM bus length, µm | 106,178 | 120,672 |
| Estimated maximum frequency, MHz | 64.96 | 67.89 |
| Worst setup, ns | 1.2712 | 1.9353 |
| Worst hold, ps | 68.83 | 67.26 |

The split adds 6.2% to macro area and 2.6% to total routed wire
length. The [DEF tracing script](../scripts/placement_report.py)
follows address, read, write and mask nets through buffers. Address
wiring grows from 4.90 to 11.09 mm as there are now two sets of
address pins per channel.

## How to read the power results

**Historical comparison.** Both sets of power tables in this section
used the original VCD window. See the [paired audit](sram-power-audit.md)
for the corrected measurements, assumptions and conclusion.

The [comparison CSV](sram-banks-power.csv) contains both estimates
for both layouts, register and clock power, SRAM power, operation counts
and measurement lengths for every workload and corner. Each table
below shows **new total core mW (change from the two-macro design)**.
Negative percentages mean less power. Group changes are ratios of
arithmetic means, giving each workload equal weight.

The standard analysis runs OpenSTA on the functional gate-level VCD,
routed netlist and nominal SPEF with the PDK Liberty models. The old
layout's 51 totals were reproduced before comparison. The profiles
include cell and memory switching, internal power and modeled leakage.
They omit pad and board power, external PHYs and delay-induced glitches.
These are estimates, with no measurements from silicon.

There is a material modeling issue for this particular comparison.
In the old design the SRAM clock can run while MEN is low. Read and
write controls are correlated with the active edges. VCD activity
annotation alone does not capture that correlation in the conditional
`A_CLK` internal energy. For example, the old dual-SPI profile reads
50 words over 833 clocks at typical PVT. The standard power report
attributes about 6.2 µW to those clock arcs, while the library's
49.634 pJ per read gives 178.8 µW over the same window.

The [cross-check](../scripts/sram_energy.py) samples the control
signals immediately before each actual SRAM rising edge. It isolates
the modeled clock contribution by repeating power analysis with just
the eight `A_CLK` internal energy entries zeroed in a disposable library
copy. It then adds the energy for the observed operations, divided by
the simulated time. Every other power term stays in place. Timing and
the standard reports use the original libraries. This check targets
one known source of error and still depends on the accuracy of the
library and digital activity model.

At typical PVT, a single 32-bit access costs 26.006 pJ for a read or
33.4496 pJ for a write in these clock arcs, compared with 49.634 or
63.4365 pJ on a 64-bit macro. A packet byte therefore costs about half
as much in the array. A full instruction read takes 52.012 pJ across
both banks, about 4.8% more. Clock tree, control, data wiring and
leakage costs determine the rest of the change.

### What changed in the memory

The following profiles run both channels. The clock counts include both
channels and all banks. On the old layout most edges had MEN low. On
the split layout each pulse is an actual read or write. A full fetch
counts as two bank reads. These counts are from the same measurement
windows as the power reports and exclude host program loading.

| Workload | Cycles | Old pulses | New pulses | Old reads | New reads | Writes in either layout |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| USB TX | 4,352 | 8,704 | 48 | 24 | 32 | 16 |
| USB RX | 4,352 | 8,704 | 28 | 4 | 8 | 20 |
| Ethernet TX | 4,272 | 8,544 | 308 | 154 | 188 | 120 |
| Ethernet RX | 4,272 | 8,544 | 136 | 4 | 8 | 128 |
| SPI, both | 833 | 1,666 | 100 | 50 | 100 | 0 |

At typical PVT the clock group averages 379.6 µW, down from
390.0 µW. Across the four packet profiles, estimated macro power with
access counts falls from 112.4 to 63.5 µW. Across the other 13
profiles it is essentially flat at 34.4 µW. Savings on those profiles
come primarily from the clock network.

### Standard OpenSTA power

29 of 51 comparisons show lower power and 22 show higher power.
The mean across all 51 cases rises from 0.87449 to 0.89592 mW
(+2.45%). All totals in this table are in mW.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| USB TX | 0.7122 (+0.65%) | 0.9006 (+0.45%) | 1.2297 (+0.18%) |
| USB RX | 0.7145 (-0.16%) | 0.9033 (-0.30%) | 1.2321 (-0.53%) |
| Ethernet TX | 1.0068 (+7.52%) | 1.2673 (+6.79%) | 1.7026 (+6.23%) |
| Ethernet RX | 0.9132 (+3.31%) | 1.1534 (+2.91%) | 1.5553 (+2.51%) |
| Both stopped | 0.1778 (+0.07%) | 0.2300 (-0.46%) | 0.3913 (-1.15%) |
| TX wait | 0.3788 (-1.48%) | 0.4808 (-1.69%) | 0.7025 (-2.01%) |
| Pin guard | 0.3647 (-2.48%) | 0.4632 (-2.58%) | 0.6789 (-2.74%) |
| Deadline | 0.4982 (-2.16%) | 0.6305 (-2.25%) | 0.8876 (-2.42%) |
| Capture | 0.8404 (-0.46%) | 1.0609 (-0.50%) | 1.4202 (-0.77%) |
| Capture and deadline | 0.9769 (-0.44%) | 1.2314 (-0.49%) | 1.6329 (-0.72%) |
| Timed wait | 0.6444 (-0.93%) | 0.8148 (-0.98%) | 1.1163 (-1.23%) |
| Pulse TX | 0.6907 (+0.91%) | 0.8715 (+0.71%) | 1.1884 (+0.42%) |
| UART TX | 0.6528 (-0.79%) | 0.8257 (-0.89%) | 1.1304 (-1.12%) |
| PS/2 RX | 0.4899 (-1.65%) | 0.6198 (-1.75%) | 0.8742 (-1.94%) |
| SPI, lane 0 | 0.6880 (+10.90%) | 0.8661 (+10.04%) | 1.1888 (+9.11%) |
| SPI, lane 1 | 0.6884 (+9.70%) | 0.8652 (+8.86%) | 1.1874 (+8.06%) |
| SPI, both | 1.0073 (+16.06%) | 1.2595 (+14.96%) | 1.6845 (+14.28%) |
| **Mean** | **0.6732 (+2.91%)** | **0.8496 (+2.56%)** | **1.1649 (+2.11%)** |

### Power with counted SRAM accesses

This initial model showed lower power in all 51 cases. The corrected
window reveals one regression with both channels stopped at slow PVT.
The mean falls from 0.92129 to 0.89742 mW (−2.59%).
All totals in this table are in mW.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| USB TX | 0.7132 (-2.68%) | 0.9019 (-2.67%) | 1.2309 (-2.77%) |
| USB RX | 0.7159 (-2.26%) | 0.9050 (-2.27%) | 1.2337 (-2.37%) |
| Ethernet TX | 1.0175 (-8.31%) | 1.2803 (-8.06%) | 1.7156 (-8.04%) |
| Ethernet RX | 0.9242 (-5.66%) | 1.1668 (-5.51%) | 1.5684 (-5.42%) |
| Both stopped | 0.1765 (-0.66%) | 0.2284 (-1.12%) | 0.3893 (-1.65%) |
| TX wait | 0.3775 (-3.05%) | 0.4793 (-3.15%) | 0.7005 (-3.32%) |
| Pin guard | 0.3644 (-2.89%) | 0.4628 (-2.96%) | 0.6784 (-3.08%) |
| Deadline | 0.4979 (-2.46%) | 0.6301 (-2.52%) | 0.8872 (-2.68%) |
| Capture | 0.8400 (-0.65%) | 1.0605 (-0.67%) | 1.4197 (-0.93%) |
| Capture and deadline | 0.9766 (-0.72%) | 1.2310 (-0.75%) | 1.6324 (-0.98%) |
| Timed wait | 0.6446 (-1.09%) | 0.8150 (-1.13%) | 1.1165 (-1.38%) |
| Pulse TX | 0.6910 (-1.58%) | 0.8718 (-1.62%) | 1.1888 (-1.82%) |
| UART TX | 0.6530 (-1.61%) | 0.8260 (-1.66%) | 1.1308 (-1.85%) |
| PS/2 RX | 0.4899 (-2.37%) | 0.6198 (-2.42%) | 0.8742 (-2.57%) |
| SPI, lane 0 | 0.6880 (-0.78%) | 0.8661 (-0.83%) | 1.1888 (-1.20%) |
| SPI, lane 1 | 0.6884 (-1.74%) | 0.8652 (-1.80%) | 1.1874 (-2.08%) |
| SPI, both | 1.0089 (-0.50%) | 1.2613 (-0.53%) | 1.6870 (-0.85%) |
| **Mean** | **0.6746 (−2.52%)** | **0.8513 (−2.52%)** | **1.1664 (−2.68%)** |

## Verification

- Configuration, lint and all 115 tooling tests passed. Each FIFO build
  passed 264 standalone cases over 6,400 cycles. The Yosys SAT check of
  40 packet clock-enable assertions passed.
- All 53 RTL tests passed in each of the one-, two- and four-bank FIFO
  configurations. The routed build uses one gate per FIFO. The [testbench](../test/tb.v)
  runs two 256 × 64 reference memories alongside the split RTL,
  comparing complete fetched words and selected packet read halves.
- All 48 functional gate-level tests passed, including [direct observation
  of all four SRAM clocks](../test/field_checks.py), unaligned transfers
  across bank and row boundaries, and byte address 2047. This is
  functional gate simulation. Timing was checked separately by STA.
- All 17 workload windows had identical external traces. Reassembling
  the banks gave identical logical accesses by cycle, channel, row,
  direction, mask and masked write data. All 66,359 previous and 67,029
  new pins reported by OpenSTA were annotated for each corner.
- The routed layout passed connectivity on both supply rails, slew,
  capacitance, fanout, antenna, routing DRC, illegal overlap, LVS,
  clock ownership and post-route timing checks. The final GDS and
  OASIS compared equal across all 28 layers, instance placement and
  labels. All ten Tiny Tapeout prechecks passed, including the pin
  comparison against the IHP 8 × 4 template and full KLayout DRC on
  the GDS. The separate LibreLane Magic and KLayout DRC steps are
  disabled.

### Startup simulation check

An additional comparison covered 1,927 matching named register
outputs and eight I/O and clock signals. Eight autogenerated register
outputs were outside that comparison. In 15 windows all these traces
agreed directly. In the original USB RX and PS/2 runs, a single unused
scratch bit, `lane0.scratch[3][0]`, held a static `X` in the new
netlist and zero in the old one. No external trace differed.

At START the previous SRAM output is undefined. The gate netlist
uses one signal on two paths into the scratch write logic. With the
observed start controls the paths combine as `a & ~a`, which is zero
for either binary input and unknown in four-state simulation. An
isolated replay of the four actual cells driving `_32672_/D` confirmed
a zero write for all eight binary combinations of the two unknowns
and feedback. Replaying both workloads on both netlists with the
SRAM output registers initially all zero or all one reproduced every
compared register and I/O trace. The largest power change over these
24 corner rechecks was 1 nW. The tables retain the original uninitialized
simulations.

## Reproducing the results

The current VCD driver corrects the measurement window and compact
vectors. Follow the [paired audit instructions](sram-power-audit.md#reproduction-in-wsl)
to reproduce the updated comparison. The historical reports above use
the earlier driver.

In WSL, after [tool and PDK setup](../README.md), run the following
from the repository root. Keep the previous layout's reports in a
separate directory when comparing designs.

```sh
source .venv/bin/activate
make verify
make hold-report
POWER_KEEP_VCD=1 make power
python scripts/sram_energy.py
```

`make verify` includes the clock and layout checks. The [test guide](../test/README.md)
describes the independent FIFO configurations and measurement windows.
Standard estimates are in `test/output/power/power.csv`. Edge-counted
results and logical access traces are in `test/output/power/sram-audit/`.
Use each layout's own macro libraries, constraints, netlist, parasitics
and VCDs. Match workloads and corners by name.

This WSL build used LibreLane 3.1.0rc1 and the IHP SG13CMOS5L PDK.
Synthesis, placement and routing were run for the new RTL. Routing
was resumed from the first extracted checkpoint to apply the electrical
repairs, prune holds and trim clocks. Gate simulations and power profiles
ran in disjoint groups on the final netlist. The local TT package and
extracted layout are in `tt_submission` and `runs/wokwi/final`.
The previous local layout and reports are backed up in
`.tools/sram-banks/previous`. Local metadata identifies Git base
`e9fb7e1`. The split-bank changes are in the working tree.
