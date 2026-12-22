# Revision 4 placement and SRAM routing

This layout is the baseline for the [clock tree update](clock-skew.md).
The configuration, diagrams and measurements below describe the earlier layout.

This layout keeps the same RTL, two SRAM macros and 8 × 4 tile footprint.
Putting related logic closer together and rebuilding the buffer trees
reduced routed wirelength by **20.7%** and the number of buffers and delay
cells by **35.9%**. The design still meets **60 MHz** in all three configured
corners. The main tradeoff is reduced slow-corner setup margin.

![Standard cells and repair cells at the same scale](placement.png)

| Post-route metric | [Original](revision4.md) | Optimized |
| --- | ---: | ---: |
| Total wirelength reported by OpenROAD | 1,257.209 mm | 996.403 mm |
| Vias | 164,114 | 148,455 |
| Mean logic connection distance | 79.01 µm | 67.48 µm |
| 90th percentile logic distance | 224.58 µm | 184.02 µm |
| Instances before physical fill | 26,977 | 23,249 |
| Core utilization | 44.41% | 41.91% |
| Synthesis buffers | 2,496 | 0 |
| Wire, length and load repair | 2,855 | 768 |
| Fanout repair | 1,065 | 1,653 |
| I/O and SRAM isolation | 22 | 62 |
| Hold repair | 3,227 | 3,466 |
| Clock buffers | 805 | 760 |
| **All buffers and delay cells** | **10,470** | **6,709** |
| Signal inverters | 795 | 795 |
| Clock inverters | 118 | 125 |

The four repair rows total **7,169 → 5,949**. With the separate synthesis
buffers included, the non-clock total fell from 9,665 to 5,949.
The number of hold cells increased by 239. The number of combinational
signal inverters was unchanged. Counts come from actual instances in the
routed DEF. The aggregate metrics file retains the earlier synthesis
buffer count after removal. Recounting the buffer masters in the final
cell-frequency table avoids double counting.

![Metal2, Metal3 and Metal4 routes for the two SRAM bus trees](sram-routing.png)

SRAM bus wiring fell **17.1%**, from 122.33 to 101.47 mm. Read trees
alone fell from 105.88 to 85.71 mm even though their average pin-to-logic
distance increased from 296.79 to 315.81 µm. Metal2 bus wiring fell 49.0%.
The fraction of bus wire on Metal4 rose from 10.3% to **23.6%**.
The final design kept **97.6%** of short cell-pair wiring and **98.2%**
of wiring feeding register D inputs on Metal2 and Metal3.
Of the 128 read bits, 110 now drive just one direct load. The maximum
direct load count is six. The final masks, addresses and read/write data
together cover 820 physical nets including the intermediate branches.
These percentages describe routed length, not a guarantee about each net.

## Extracted timing and checks

The 16.666 ns clock, 0.25 ns uncertainty, 20% I/O delays and timing derates
are unchanged. Values are worst slack in ns. The last two columns cover
all 19 integrated clock gates.

| Logic corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Slow 1.08 V, 125 °C | +0.1879 | +0.1274 | +0.8863 | +1.1291 |
| Typical 1.20 V, 25 °C | +6.1411 | +0.2169 | +6.8925 | +0.6071 |
| Fast 1.32 V, −40 °C | +8.5227 | +0.0409 | +10.3634 | +0.3087 |

The worst setup margin fell from +1.4596 to +0.1879 ns. Worst hold
fell from +0.0605 to +0.0409 ns. All three analyses share one nominal
SPEF. The fast SRAM model uses −55 °C. These are the available PVT
checks, without an independent RC corner sweep.

The first compact routes failed electrical checks. Rebuilding the buffer
trees and strengthening 19 SRAM write drivers addressed the write-side
slew limits. A local buffer on each of 44 read branches keeps the
macro loads within limits. The read branch thresholds are 280 µm for
a single load, 215 µm for two or three and 150 µm for four or more.
A remaining 45 ps fast-corner hold violation from `host_sync[5]` to
`lane0.half_tx` was fixed with one delay cell on the destination D input.

After the first detailed routing pass had used all three antenna repair
iterations, one Metal2 branch on `lane1.stream.pending[5]` still exceeded
the antenna ratio. A second OpenROAD detailed routing pass on the routed
database resolved it. The final reports have zero route DRC, antenna,
fanout, transition, capacitance, setup and hold violations.

The build passed LVS, power and ground connectivity, the ten Tiny Tapeout
precheck tests including KLayout DRC on the packaged GDS, 96 software
tests, 49 RTL tests and 45 routed gate-level functional tests. The
functional simulations use cell models without delay annotation. Timing
comes from extracted STA. The flow uses Magic for overlap checks and
Netgen for LVS. Full Magic DRC is disabled for the abstract SRAMs.

## Power at 60 MHz

Each entry gives estimated core power in mW followed by the change from
the original revision 4 layout on the same workload. OpenSTA used the
routed netlist, extracted parasitics and fully annotated gate-level VCDs.
All 45 workload and corner combinations decreased, by 2.6% to 8.4%.
These estimates exclude external PHYs, board loads and host programming.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Both stopped | 0.2023 (-8.2%) | 0.2598 (-6.5%) | 0.4288 (-3.8%) |
| TX wait | 0.4168 (-8.4%) | 0.5281 (-7.6%) | 0.7618 (-6.0%) |
| Pin guard | 0.4059 (-8.4%) | 0.5139 (-7.6%) | 0.7422 (-6.0%) |
| Capture | 0.8929 (-5.9%) | 1.1268 (-5.5%) | 1.4983 (-4.8%) |
| Deadline | 0.5428 (-6.4%) | 0.6847 (-5.8%) | 0.9540 (-4.7%) |
| Capture and deadline | 1.0316 (-5.1%) | 1.2992 (-4.8%) | 1.7122 (-4.2%) |
| PS/2 RX | 0.5316 (-6.5%) | 0.6703 (-5.8%) | 0.9359 (-4.7%) |
| Timed wait | 0.6927 (-6.5%) | 0.8749 (-6.0%) | 1.1892 (-5.1%) |
| UART TX | 0.7004 (-6.9%) | 0.8852 (-6.4%) | 1.2023 (-5.5%) |
| Pulse TX | 0.7261 (-7.0%) | 0.9167 (-6.5%) | 1.2413 (-5.6%) |
| SPI channel 0 | 0.6605 (-7.4%) | 0.8361 (-6.9%) | 1.1454 (-5.9%) |
| SPI channel 1 | 0.6662 (-8.1%) | 0.8423 (-7.6%) | 1.1534 (-6.5%) |
| Dual SPI | 0.9143 (-7.4%) | 1.1529 (-7.0%) | 1.5396 (-6.2%) |
| Dual USB data TX | 3.6843 (-2.7%) | 4.6244 (-2.7%) | 5.8197 (-2.6%) |
| Dual Ethernet TX | 3.7339 (-3.2%) | 4.6962 (-3.2%) | 5.9252 (-3.1%) |

## Why the original layout had so many buffers

OpenROAD classified 7,169 cells as timing repairs. Of these, 3,227 were
hold delay cells, 1,065 limited fanout, 2,855 handled wire length, load or
transition, and 22 served inputs or SRAM masks. The mapped design also
contained 2,496 regular buffers. A shorter path can still need added delay
to meet hold timing. The 795 signal inverters are logic and cannot be
dropped indiscriminately.

The change keeps the two 256 × 64 SRAMs, power grid, pin assignment,
clock buffers and RTL fixed. It disables the global placer's congestion
inflation, which previously inflated effective cell area by 22.14%, and
lets OpenROAD rebuild the synthesis buffer trees after global placement.
The [configuration](../src/config.json) uses a 57% placement target,
430/350 µm repair thresholds after placement/global routing and a
[0.57 ns implementation transition target](../src/pnr.sdc). The
[signoff constraints](../src/signoff.sdc) and library checks are unchanged.

| Placement trial | Global HPWL (mm) | Mean logic distance (µm) | 90th percentile (µm) | SRAM read to logic (µm) |
| --- | ---: | ---: | ---: | ---: |
| 53%, congestion inflation | 847.1 | 78.75 | 223.62 | 296.78 |
| 63%, congestion inflation | 784.6 | 73.36 | 204.18 | 302.60 |
| 53%, no inflation | 733.8 | 69.20 | 190.02 | 313.13 |
| 64%, no inflation | 681.1 | 64.27 | 174.12 | 316.52 |
| 57%, upper 151 µm reserved during placement | 716.5 | 70.51 | 204.66 | 340.87 |
| 57%, rebuilt buffer trees | 710.9 | 67.21 | 183.78 | 315.82 |

HPWL is OpenROAD's global placement half-perimeter wirelength estimate.
Distances use legal placement, before clock tree synthesis. The first four
trials have identical repair settings. The 64% trial had the shortest
global estimate. Rebuilding the trees at 57% gave lower **legalized** HPWL
(759.1 vs 813.0 mm) with room for clock and hold repair. Reserving the
upper strip spread loads horizontally and hurt SRAM locality.

## Where the buses actually run

In the original layout, 121 of 128 read pins had just one direct load and
seven had two. Each bit reached 10.89 functional inputs on average and
up to 33 after following its buffer and inverter branches. A macro's
distance to those endpoints can increase even as the shared tree gets
shorter. Both metrics matter.

The IHP 5L technology LEF gives Metal2 and Metal4 the same vertical
preference and 0.103 Ω/square sheet resistance. Metal3 is the horizontal
layer within the allowed signal range. Tiny Tapeout reserves TopMetal1
for chip power. SRAM terminals use Metal2. Long vertical runs are the
useful targets for moving traffic off Metal2.

With `SRAM_BUS_GUIDES` enabled, [the guide step](../scripts/sram_guides.tcl)
traces data, mask and address buses through repeaters to the first logic
boundary. It replaces straight Metal2 spans of at least eight routing
grid intervals (57.6 µm here) with Metal4 guides and connects back at
each end. It skips intermediate taps, existing Metal4 routes and antenna
jumpers. The detailed router retains freedom to resolve pin access and
DRC. There is no blanket restriction on local nets or clock routing.

### Controlled routing comparison

These two completed experiments use **identical** 53% placement, sizing
and clocks. The figures include antenna repair. Neither trial was used
for signoff because the SRAM loads and fanout failed electrical checks.

| Routed metric | Ordinary guides | Selective Metal4 |
| --- | ---: | ---: |
| SRAM bus trees on Metal2 | 32.95 mm | 23.39 mm |
| SRAM bus trees on Metal3 | 57.72 mm | 57.55 mm |
| SRAM bus trees on Metal4 | 15.59 mm | 25.05 mm |
| SRAM bus vias | 7,880 | 7,685 |
| Short cell-pair wire on Metal2/3 | 97.78% | 97.73% |
| Register data input wire on Metal2/3 | 97.44% | 97.51% |
| Total wire, OpenROAD | 1,115.696 mm | 1,115.112 mm |
| Total vias | 156,041 | 155,344 |
| Worst setup / hold at 60 MHz | +1.6768 / +0.1404 ns | +1.7530 / +0.1432 ns |

Layer guidance freed Metal2 tracks and barely changed total wirelength.
Most of the wire savings came from placement and rebuilding the trees.
The [SRAM driver step](../scripts/sram_drive.tcl) sizes weak write paths
and isolates long or heavily loaded read branches using the actual pin
positions. The local buffers limit the load seen by the macro's 64 fF
read outputs.


## Reproducing the results

Use the project's WSL environment and the pinned IHP 5L tools. The
configuration sets six OpenROAD threads to match this run. The additional
detailed routing step appears as `OpenROAD.DetailedRouting-1`.

```bash
make check
make harden
make precheck
make test-gl
make power
python scripts/placement_report.py runs/wokwi/final/def/*.def
```

The local build ran in stages. After global-route timing repair it resumed
with driver sizing, route guides and detailed routing. The successful
second routing pass originally had an eight-iteration ceiling. It needed
one antenna repair. Replaying the second pass with the normal three-iteration
ceiling and the project configuration produced identical DEF and Verilog netlist
files. The driver and guide replay likewise matched the placed DEF, netlist
and routing guides. Synthesis and the earlier placement steps were shared
across these replays.

The [report script](../scripts/placement_report.py) reads placed coordinates
and the SRAM pin rectangles, with the macro orientation applied. Add
`--bus-list filename.txt` to export traced DEF net names. Logic distances
use 32,349 directed driver-to-load connections, walking through buffers,
inverters and delay cells. They are rectilinear centre distances and
exclude macro, clock, reset and tie drivers. Short pairs are two-terminal
non-bus cell connections up to 50 µm apart. The register data metric
includes the net branches feeding D pins through intervening repeaters.
It measures only the last logic-to-register portion of a path.

The figures and bus metrics sum DEF wire centrelines. Patch shapes and
wire extensions account for small differences from the detailed router's
total. Bus sets are deduplicated before summing. Physical-only filler,
decap, power and ground routing are omitted from the diagrams.
