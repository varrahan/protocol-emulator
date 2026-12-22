# Revision 4 clock tree at 60 MHz

This study covers the earlier layout. See [packet configuration and hold results](packet-gates.md) for the new build.

The new layout uses **408 fewer hold repair cells** (−11.8%) than the
[placement and SRAM routing baseline](placement.md). Worst setup slack rose
from **+0.188 to +1.033 ns** and worst hold slack from **+40.9 to +88.5 ps**.
Both edges have a smaller clock arrival spread at every configured corner.
The RTL, 8 × 4 outline, two SRAMs, 19 integrated clock gates and legal
placement before clock tree synthesis are unchanged.

The [hold repair study](hold-repair.md) traces the remaining 3,058 cells
and tests a 2,726-cell alternative in a separate route.

## Extracted timing

All values below are in ns. Setup and hold cover all constrained paths.
Gate setup and hold show the worst enable checks over the 19 clock gates.

| Logic corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Slow · 1.08 V · 125 °C | +1.0325 | +0.3692 | +1.0325 | +1.0527 |
| Typical · 1.20 V · 25 °C | +6.4809 | +0.2536 | +6.9669 | +0.5438 |
| Fast · 1.32 V · −40 °C | +8.7539 | +0.0885 | +10.3761 | +0.2603 |

The slow setup limit is the enable path from `lane0.sram/A_DOUT[54]` to
`lane0.exec_gate`. The fast hold limit runs from `lane0.stream.total[7]` to
`lane0.packet_size[10]`. The limiting corner's reported frequency estimate
is 63.97 MHz. The verified constraint remains **16.666 ns** with 0.250 ns
uncertainty, 20% I/O delays and 0.95/1.05 timing derates.

All three cases use the nominal extracted SPEF. The fast SRAM library is
characterized at −55 °C paired with −40 °C logic. Coverage is limited to
these three configured PVT combinations with a single RC extraction.

## Clock arrival and skew

Each pair shows baseline → final in ns. OpenSTA `report_clock_latency`
measures the range between early and late clock sink arrivals. The last
two columns use OpenROAD's per-corner `report_clock_skew` values for
timing-related endpoints. Those reports include enable checks, uncertainty
and clock reconvergence corrections. The worst slow-corner pair includes
the path from the host synchronizer to the shared clock gate.

| Corner | Rising spread | Falling spread | Setup skew | Hold skew |
| --- | ---: | ---: | ---: | ---: |
| Slow | 0.9056 → 0.8442 | 0.9245 → 0.8037 | 3.1598 → 3.0374 | 2.2060 → 2.1257 |
| Typical | 0.5724 → 0.5379 | 0.5850 → 0.5275 | 2.0797 → 1.9803 | 1.2580 → 1.2155 |
| Fast | 0.3819 → 0.3610 | 0.3928 → 0.3684 | 1.4467 → 1.4016 | 0.7218 → 0.7185 |

## What changed

* [CTS configuration](../src/config.json) keeps the ×8 input driver, ×2
  tree and 75 µm buffer spacing. The requested cluster size rose from
  five to seven. A 180 µm trial overloaded seven branches with 16 to 32
  loads. Even 78 µm overloaded the FIFO store clocks. The new guard
  checks the eight-load limit before routing.
* [Clock balancing](../scripts/clock_input.tcl) removes 13 single-load
  delay cells while retaining the final driver and every fanout point.
  It removes three stages on lane 0's private SRAM branch and two on lane 1's,
  one per loader subtree upstream of the SRAM, two per shared context and
  execution branch, and two on the always-on register branch. The clock
  gates and their enables are unchanged.
* The implementation hold margins changed from 80 to 40 ps after CTS and
  from 170 to 120 ps after global routing. These additional repair targets
  influence buffer insertion only. The signoff SDC is unchanged. At the
  original 170 ps target an early trial still needed 3,524 hold cells.
  The final count reflects both clock balancing and repair policy.
* [SRAM and fanout repair](../scripts/sram_drive.tcl) extends SRAM driver
  sizing to enable and address signals. Antenna protection had put seven
  diodes on one eight-load data branch. One ×2 buffer divides it into
  two eight-load branches, preserving all seven diodes. This build closed
  with one detailed-routing step including its internal antenna repairs.

| Physical metric | Baseline | Final |
| --- | ---: | ---: |
| Hold cells after CTS repair | 2,834 | 2,394 |
| Added during global-route repair | 631 | 663 |
| Local half-duplex hold cell | 1 | 1 |
| **Total hold repair cells** | **3,466** | **3,058** |
| Clock buffers including delay and load buffers | 760 | 739 |
| Clock inverter loads | 125 | 158 |
| All buffers and delay cells | 6,709 | 6,279 |
| Instances before fill | 23,249 | 22,850 |
| Core utilization | 41.91% | 41.36% |
| Wirelength | 996.403 mm | 985.786 mm |
| Vias | 148,455 | 146,734 |

The number of dummy inverter loads increased by 33. The smaller clock
buffer count alone cannot predict the power change.

## Power by workload

Total estimated power decreased in **45 of 45** comparisons. The mean
reduction was **1.65%** for the core and **3.08%** for OpenSTA's clock group.
These are unweighted means of each workload and corner's percentage change.
At typical PVT, pin guard saved 3.11%, while the two Ethernet engines
saved 0.42%. The larger Ethernet load still saved more absolute power
(19.7 µW versus 16.0 µW).

Each cell gives final core power in mW and the change from the same workload
on the previous layout. The [comparison CSV](clock-skew-power.csv) includes
both totals and clock-group readings for each pair.

OpenSTA used each design's routed netlist, nominal SPEF and functional
gate-level switching traces at 60 MHz. All 69,263 baseline and 68,467 final
activity pins were annotated in each respective report. The estimates
exclude host programming, board loads and external transceivers. They do
not model all delay-dependent glitches or replace silicon measurements.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Both stopped | 0.1995 (-1.4%) | 0.2571 (-1.0%) | 0.4257 (-0.7%) |
| TX wait | 0.4034 (-3.2%) | 0.5120 (-3.1%) | 0.7417 (-2.6%) |
| Pin guard | 0.3926 (-3.3%) | 0.4979 (-3.1%) | 0.7224 (-2.7%) |
| Capture | 0.8784 (-1.6%) | 1.1093 (-1.6%) | 1.4766 (-1.4%) |
| Deadline | 0.5304 (-2.3%) | 0.6699 (-2.2%) | 0.9358 (-1.9%) |
| Capture and deadline | 1.0180 (-1.3%) | 1.2829 (-1.3%) | 1.6921 (-1.2%) |
| PS/2 RX | 0.5192 (-2.3%) | 0.6555 (-2.2%) | 0.9176 (-2.0%) |
| Timed wait | 0.6804 (-1.8%) | 0.8601 (-1.7%) | 1.1709 (-1.5%) |
| UART TX | 0.6882 (-1.7%) | 0.8707 (-1.6%) | 1.1843 (-1.5%) |
| Pulse TX | 0.7140 (-1.7%) | 0.9022 (-1.6%) | 1.2235 (-1.4%) |
| SPI channel 0 | 0.6471 (-2.0%) | 0.8201 (-1.9%) | 1.1256 (-1.7%) |
| SPI channel 1 | 0.6536 (-1.9%) | 0.8272 (-1.8%) | 1.1346 (-1.6%) |
| Dual SPI | 0.9018 (-1.4%) | 1.1380 (-1.3%) | 1.5211 (-1.2%) |
| Dual USB data TX | 3.6687 (-0.4%) | 4.6069 (-0.4%) | 5.8012 (-0.3%) |
| Dual Ethernet TX | 3.7166 (-0.5%) | 4.6765 (-0.4%) | 5.9039 (-0.4%) |

## Verification and reproduction

Documentation, lint, the SRAM LEF check, 96 software tests, 49 RTL tests
and 45 gate-level tests passed. The latter ran in six independent groups on
the exact packaged netlist. Both rails are connected. There were no setup,
hold, pulse-width, clock-gating, slew, capacitance, fanout, routing DRC,
antenna, overlap or LVS violations. All ten Tiny Tapeout prechecks passed,
including KLayout DRC on the packaged GDS. The SRAM flow uses Magic for
extraction and Netgen for LVS. Full Magic DRC remains disabled for the
abstract SRAMs.

The local build ran from RTL through global-route repair, then resumed
from that checkpoint for the data branch fix, detailed routing, extraction,
and final checks. The same steps are part of the project flow. In the
[WSL environment](../README.md#local-development-in-wsl), run

```sh
make check
make harden  # includes make check-layout
make precheck
make test-gl
make power
python scripts/placement_report.py runs/wokwi/final/def/*.def
```

The [clock checker](../scripts/check_clocks.py) reports rising and falling
sink spreads and checks every gate at every corner. See
`runs/wokwi/clock-checks/` for the reports, `runs/wokwi/final/metrics.csv`
for path skew and slack, and `test/output/power/power.csv` for power groups.
