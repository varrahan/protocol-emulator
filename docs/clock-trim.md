# Selective clock tree trimming at 60 MHz

The [four-bank implementation](packet-banks.md) supersedes this study.
Here, “current” refers to the earlier 809-buffer layout.

The trimmed layout meets 60 MHz at all three configured IHP corners.
It uses 809 clock buffers and reduces estimated total power in **all 45
workload and corner pairs** compared with the [811-buffer layout](packet-gates.md).
Across cases, the mean saving is 2.635% for the whole design and 5.053%
for OpenSTA's clock group. At typical PVT with equal time in each
workload, power falls from 1.1918 to 1.1684 mW, a 1.97% reduction.

The main tradeoff is fast-corner hold margin. Global hold slack fell
from 100.846 to 77.074 ps. The lowest slack on the 374 destinations
affected by hold pruning is 113.601 ps, only 3.601 ps above the guard.

## Implementation

The [LibreLane flow](../src/config.json) inserts two steps after the
existing post-hold detailed route. Clock tree synthesis still starts
with ×2 drivers, followed by the ×8 primary input adjustment. The new
steps operate on the routed clock trees without changing RTL, SRAM
placement, FIFO banking or the eight CRC configuration gates.

1. [Project.TrimClocks](../librelane_plugin_hold.py) follows the
   [clock connections](../scripts/clock_trim.py) and selects two serial
   balancing chains. The always-on chain has 20 stages and the core chain
   has 15. Bypass the fifth stage of each, keep the first and last at ×2,
   and downsize the other 17 and 12 stages to ×1.
2. The same step downsizes 63 capture, eight watchdog and 11 sequencer
   leaves. Each drives only registers and optional dummy loads, with a
   maximum of five loads. Five sensitive sequencer endpoints identified
   below 150 ps in the pre-trim study and the capture measuring bit keep
   their entire leaf at ×2. The [study](clock-buffers.md) explains why
   the configuration trees stay intact.
3. [OpenROAD](../scripts/trim_clocks.tcl) clears the wires touching
   those changes, checks placement and updates global routing.
   Project.RouteClocks performs [detailed routing](../scripts/route_pruned.tcl)
   with the primary route fixed. Extraction and all subsequent timing
   and physical checks use the new route.

The [layout checker](../scripts/check_layout.py) reconstructs the selection
from the pre-trim netlist, checks the exact final driver and connection
of every clock load and reconciles sizes with the routed DEF and metrics.
It rejects any other bypass, resize or reconnection. The saved lists
are in the trim step's `bypass.txt` and `resize.txt`. They are generated
from connectivity each run.

| Routed metric | Before | Trimmed |
| --- | ---: | ---: |
| Clock buffers, including 12 dummy loads | 811 | 809 |
| ×8 / ×2 / ×1 | 1 / 810 / 0 | 1 / 697 / 111 |
| Balancing stages | 71 | 69 |
| Clock buffer area, µm² | 7,371.91 | 7,152.36 |
| Standard cell area, µm² | 301,923 | 301,704 |
| Utilization including SRAM | 40.415% | 40.397% |
| Routed wire length, µm | 1,002,999 | 1,003,011 |
| Vias | 145,285 | 145,328 |
| Hold cells | 2,443 | 2,443 |

## Timing and clock checks

The period is 16.666 ns with 250 ps uncertainty, 20% I/O delays and
0.95/1.05 early and late derates. All three PVT corners use nominal
extracted interconnect. The fast SRAM library is characterized at −55 °C.

| Logic corner | Setup, ns | Hold, ps | Gate setup, ns | Gate hold, ps | Pruned minimum, ps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 1.864860 | 250.414 | 2.274224 | 792.402 | 622.110 |
| Typical, 1.20 V, 25 °C | 6.726432 | 262.005 | 7.744192 | 381.743 | 296.859 |
| Fast, 1.32 V, −40 °C | 8.926883 | 77.074 | 10.692736 | 163.477 | 113.601 |

Setup and hold total negative slack are zero. All 27 clock gates pass
both enable checks at each corner. The limiting setup path connects
`lane1.sram/A_DOUT[46]` to `lane1.rx_used[2]`. The fast hold path runs
from `host_sync[6]` to `lane0.nibbles[0]`. This endpoint is outside the
pruned set. All 56 records of the primary clock route are preserved.

## Power across 15 workloads

Each entry shows the trimmed layout's estimated total power in mW and
its percentage change from the previous layout at the same corner.
The [45-case CSV](clock-trim-power.csv) gives both absolute values,
annotation counts and component breakdowns.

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

| Equal time in each workload | Before, mW | Trimmed, mW | Change |
| --- | ---: | ---: | ---: |
| Slow | 0.944005 | 0.925671 | −1.94% |
| Typical | 1.191811 | 1.168380 | −1.97% |
| Fast | 1.584773 | 1.556331 | −1.79% |

The 45-case mean weights percentage changes equally. Equal-time
averages weight higher-power workloads more heavily. The USB and
Ethernet cases save about 17.6 µW each at typical PVT, a smaller
fraction of their total than in the idle and wait cases.

The [power bench](../test/power_tb.v) ran identical programs and
measurement windows on both layouts. Each netlist used its own gate
activity, corner libraries and extracted parasitics. OpenSTA annotated
67,308 pins after trimming and 67,312 before, with zero unannotated
pins in all 90 reports. These are estimates from functional simulation.
They exclude delay-induced glitches, external transceivers and board
power. Total and clock-group power decreased in every case. Leakage
alone increased in 15 cases by at most 0.010%.

## Verification and reproduction

- Verilator lint and 111 Python tests passed. The FIFO bench passed 264
  cases in 6,400 cycles. All 51 RTL tests passed with each of the one-,
  two- and four-bank FIFO options. This layout uses one gate per FIFO.
- All 46 gate-level tests passed. The six simulation groups used the
  same netlist as the Tiny Tapeout submission. All 256 FIFO bits and
  256 packet configuration bits have the expected source gates.
- The final reports show no routing, antenna, disconnected pin, overlap,
  setup, hold, slew, fanout, capacitance or filtered parasitic annotation
  violations. Netgen reported a unique LVS match. KLayout found no
  GDS/OASIS differences across 28 layers in mask geometry, placement or
  labels. All 10 Tiny Tapeout prechecks passed, including IHP KLayout
  DRC. The project uses Tiny Tapeout for full DRC and disables the
  duplicate standalone Magic and KLayout DRC steps.
- Both power rails are connected, including the 27 gates and 809 clock
  buffers. OpenROAD reported worst drops of 65.0 µV on VPWR and 56.8 µV
  on VGND. No top-level voltage-source locations were supplied, so
  these are block-level estimates.

This run reused the previous layout's post-hold checkpoint, verified
against the same RTL, floorplan, timing constraints and SRAM views.
The clock edit, detailed routing, extraction, timing, IR analysis,
stream-out, LVS, prechecks, simulations and power analysis were rerun.
The full build from RTL in WSL uses the following commands.

```sh
make verify
make hold-report
make power
python scripts/clock_inventory.py runs/wokwi
```

The current reports are in `runs/wokwi/final`, `runs/wokwi/clock-checks`,
`tt/precheck/reports`, `test/output/holds` and `test/output/power`.
The previous layout and reports are archived locally in
`.tools/clock-trim/previous`. The submission is in `tt_submission`.
