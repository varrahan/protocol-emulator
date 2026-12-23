# Four packet clock banks at 60 MHz

The [split SRAM layout](sram-banks.md) supersedes this build. The figures
below are the two-macro baseline for that comparison.

The 8 × 4 design meets **60 MHz at all three configured IHP PVT
corners**. Estimated power fell in all 51 comparisons with the
[previous 809-buffer layout](clock-trim.md). At typical PVT the
four packet tests average **1.028 mW**, down from **3.565 mW**.
The other 13 tests average 0.767 mW, down from 0.781 mW.

The tradeoff is timing headroom. Worst setup slack fell from 1.865 to
1.271 ns and worst hold slack fell from 77.1 to 68.8 ps. LibreLane's
estimated maximum frequency fell from 67.56 to 64.96 MHz. The clock
period, I/O constraints, packet formats and software interface are
unchanged.

## Which registers now get a clock

The [packet power study](packet-power.md) identified 335 registers
per lane that clocked throughout a packet. The [packet engine](../src/packet_engine.v)
now keeps 23 of those registers on the parent clock for the state machine,
line timing, edge detection and pipeline control. Four integrated gates
per lane clock the other 312 bits. A shared next-state calculation
determines the data. The [write enables](architecture.md#packet-clocks)
use the current state and protocol events.

| Clock per lane | Bits | USB TX edges | USB RX edges | Ethernet TX edges | Ethernet RX edges |
| --- | ---: | ---: | ---: | ---: | ---: |
| Parent | 23 | 4,346 | 4,339 | 4,163 | 3,477 |
| Setup | 104 | 5 | 3 | 18 | 3 |
| Bytes | 73 | 28 | 22 | 197 | 130 |
| Report | 59 | 92 | 207 | 50 | 6 |
| Symbol | 76 | 111 | 106 | 706 | 579 |

These are rising edges in the routed functional simulations. Both lanes
had identical counts. The three counters share two of the new gates.

- The report bank clocks the 8-bit turnaround counter `cooldown` when
  nonzero, including on cancel. It also clocks the 8-bit `zero_time`
  counter on USB line-zero detection and throughout SE0.
- The symbol bank updates the 7-bit Ethernet `gaps` counter at bit ticks
  for the 96-bit gap. It also holds the shifter and running CRC.
- The existing byte counter and the four 32-bit CRC configuration words
  per lane keep their own gates. No new instructions or pipeline cycles
  are required.

## Post-route timing

The period is 16.666 ns with 250 ps of clock uncertainty, 20% I/O delays
and 0.95/1.05 early and late derates. All three corners use nominal
extracted interconnect. The fast SRAM library uses −55 °C.

| Logic corner | Setup, ns | Hold, ps | Gate setup, ns | Gate hold, ps | Pruned minimum, ps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 1.271228 | 351.473 | 2.448067 | 976.485 | 621.551 |
| Typical, 1.20 V, 25 °C | 6.386618 | 238.355 | 7.861474 | 518.211 | 298.934 |
| Fast, 1.32 V, −40 °C | 8.689952 | 68.828 | 10.879094 | 253.213 | 122.618 |

Setup and hold total negative slack are zero. All 35 clock gates
pass both enable checks at every corner. The eight new gates alone have
at least 4.746 ns setup and 343.0 ps hold slack. The slow setup path runs
from `host_sync[0]` to `lane1.stream.crc[29]`. The fast hold path runs
from `host_sync[6]` to `lane0.nibbles[2]`, outside the pruned set.

## Clock and hold tuning

1. Keep the ×8 primary driver, start CTS at ×2 and adjust the two
   [SRAM clock taps](../scripts/clock_input.tcl) for the new placement.
   [Isolate the lane 0 address bit 0 driver](../scripts/sram_drive.tcl)
   and delay the fast data path to the SRAM. Preserve all 61 records
   of the detailed primary clock route through the edits.
2. [Screen local hold cells](../scripts/select_holds.py) individually
   and together, limiting removal to one per destination. Of 2,008
   candidates, 383 reached the clock preview. Model the planned driver
   changes and zero delay through bypassed stages, including competing
   short paths at register inputs. Require 130 ps in the preview to
   leave 20 ps for rerouting. Confirm and remove 360 cells.
3. [Add local delays](../scripts/prune_hold.tcl) at 11 single-load
   register inputs with projected hold below 75 ps and at least 1 ns
   spare setup across both clock models and all three corners. The first
   route without these delays had only 9.0 ps worst hold. With them the
   worst hold is 68.8 ps. The absolute power change from this extra
   protection stayed below 0.10% in every case.
4. [Trim the register clock trees](../scripts/clock_trim.py) by
   bypassing stages 5 and 10 on the always-on and shared core chains,
   and stage 5 on each packet parent chain. Reduce 451 drivers to ×1.
   The final 848 buffers include 396 ×2 and one ×8. Re-route and
   re-extract before checking actual timing without the preview overrides.

The 360 removals affect 376 distinct destinations. One unused cell
output has no timing path. The **375 timed destinations** all exceed the
110 ps post-route guard, with 12.6 ps to spare on the tightest one.
The guard applies specifically to endpoints affected by pruning.

| Physical metric | Previous | Four banks |
| --- | ---: | ---: |
| Integrated clock gates | 27 | 35 |
| Clock buffers | 809 | 848 |
| Hold delay cells | 2,443 | 2,552 |
| All timing repair buffers | 4,944 | 4,981 |
| Standard cells | 22,284 | 22,119 |
| Standard-cell area, µm² | 301,704 | 299,009 |
| Utilization including two SRAMs | 40.40% | 40.17% |
| Routed wire length, µm | 1,003,011 | 991,122 |
| Vias | 145,328 | 144,077 |

## Power across all workloads

Each entry gives the new total in mW and the signed change from the
previous layout for the same workload and corner. The [full comparison](packet-banks-power.csv)
includes both absolute values, cell groups, activity counts and totals
for the four-bank design before pruning and clock trimming.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| USB TX | 0.7076 (-75.61%) | 0.8966 (-75.37%) | 1.2275 (-73.38%) |
| USB RX | 0.7157 (-75.18%) | 0.9061 (-74.99%) | 1.2387 (-73.01%) |
| Ethernet TX | 0.9364 (-68.44%) | 1.1867 (-68.21%) | 1.6028 (-66.21%) |
| Ethernet RX | 0.8840 (-65.90%) | 1.1208 (-65.67%) | 1.5172 (-63.53%) |
| Both stopped | 0.1777 (-7.67%) | 0.2310 (-7.39%) | 0.3958 (-5.17%) |
| TX wait | 0.3845 (-1.29%) | 0.4891 (-1.29%) | 0.7169 (-0.71%) |
| Pin guard | 0.3740 (-1.31%) | 0.4755 (-1.32%) | 0.6981 (-0.72%) |
| Deadline | 0.5092 (-0.84%) | 0.6450 (-0.83%) | 0.9096 (-0.40%) |
| Capture | 0.8443 (-1.48%) | 1.0662 (-1.50%) | 1.4312 (-1.16%) |
| Capture and deadline | 0.9813 (-1.21%) | 1.2374 (-1.22%) | 1.6447 (-0.93%) |
| Timed wait | 0.6505 (-2.22%) | 0.8229 (-2.24%) | 1.1302 (-1.76%) |
| Pulse TX | 0.6845 (-1.97%) | 0.8654 (-2.01%) | 1.1834 (-1.57%) |
| UART TX | 0.6580 (-2.19%) | 0.8331 (-2.23%) | 1.1432 (-1.75%) |
| PS/2 RX | 0.4981 (-0.89%) | 0.6309 (-0.87%) | 0.8916 (-0.45%) |
| SPI, lane 0 | 0.6204 (-2.20%) | 0.7871 (-2.22%) | 1.0896 (-1.72%) |
| SPI, lane 1 | 0.6275 (-1.19%) | 0.7948 (-1.22%) | 1.0989 (-0.83%) |
| SPI, both | 0.8679 (-1.89%) | 1.0955 (-1.92%) | 1.4741 (-1.55%) |

The typical-corner mean across all 17 workloads fell from 1.4361 to
0.8285 mW (−42.31%). Across all three corners the equally weighted
mean fell from 1.4876 to 0.8745 mW (−41.22%). The original 15 workloads
alone improved by 30.21% across corners. Percentages here compare means,
with equal weight per case. Actual use will depend on the traffic mix.

At typical PVT, the mean sequential-cell power of the four packet cases
fell from 2.251 to 0.390 mW. Clock distribution fell from 1.156 to
0.478 mW. The SRAM contribution averaged 0.020 mW in both layouts.
The additional clock buffers serve smaller groups of registers and
spend more cycles idle.

The first detailed route of the new RTL, before selective pruning and
trimming, still cost 1.59% more than the previous layout when stopped
and 8.49% more in TX wait at typical PVT. The final physical changes
reduced total power by 4.64–9.38% relative to that intermediate route
across the 51 cases. This comparison includes the effects of rerouting
and hold protection.

### Measurement method

- Rerun both layouts with the same [workloads](../test/power_program.py)
  and [gate-level driver](../test/power_tb.v). The original 45 results
  match the earlier study. USB and Ethernet receive are now part of
  `make power` alongside the original 15 workloads.
- Both packet lanes run together. USB uses a stuffed DATA0 packet with
  eight data bytes over 4,352 clocks. Ethernet uses a 60-byte frame plus
  preamble, delimiter and FCS over 4,272 clocks. Each TX window includes
  descriptor execution and the applicable stores and gap. Host loading
  is excluded. RX uses the same window and payload, with 16 initial idle
  cycles and idle padding. RX checks completion, no output drive, error
  status and length. Compare each direction with its own baseline.
- Icarus supplies zero-delay gate-level VCD activity. OpenSTA uses
  the routed netlist, extracted nominal SPEF, signoff SDC and corner
  libraries. All 67,308 previous and 66,359 new activity pins were
  annotated in each report. The totals include SRAM and leakage.
  Physical I/O, external transceivers, the board and delay-induced
  glitches are outside the model. These are digital power estimates.

## Verification

- Lint, Tiny Tapeout configuration and 112 tool tests passed. The FIFO
  bench passed 264 cases over 6,400 cycles. All 52 RTL tests passed
  with one, two and four FIFO storage gates per queue. The layout uses
  one storage gate per queue. Packet banking is independent of FIFO banking.
- [Yosys SAT](../test/packet_gates.ys) proved 40 assertions covering
  reset and induction of the receive phase invariant and preservation
  of all four banks when their clocks are disabled. Removing the gap
  tick from a scratch copy caused the proof to fail as expected.
- A separate one-step SAT comparison used the previous packet RTL
  as its reference. With arbitrary inputs and equal current state,
  under reset or the proved phase invariant, all 17 output ports and
  all 53 next register values (471 RTL bits) matched. The comparison
  used each gate enable to choose between the new data and the stored
  value at a parent edge. Gate timing is checked separately.
- The routed functional netlist passed 47 tests. Five other tests
  inspect RTL-only signals. [Bank clock tests](../test/field_checks.py)
  check pulse counts and quiescence on both lanes. The four packet
  waveforms matched the previous layout at every settled timestamp
  for 1,927 named flip-flop outputs, `clk`, `uio_in`, `uio_out`,
  `uio_oe` and `uo_out`. Eight generated register names were omitted.
- The [clock checker](../scripts/check_clocks.py) verifies clock
  ownership and gate timing. The [layout checks](../scripts/check_layout.py)
  passed for routing, antenna, overlap, connectivity and electrical
  limits. Netgen reported zero LVS errors. The metrics retain 404
  unconnected shapes from initial grid generation, the same as the
  previous build. The final post-route IR report explicitly confirms
  connectivity for both VPWR and VGND.
  Worst typical block-level drops were 64.0 µV on VPWR and 67.1 µV on
  VGND. The estimate omits top-level voltage-source locations.
- The packaged netlist, SPEF, LEF and GDS match the routed outputs.
  The simulated netlist and timing inputs match the packaged design.
  KLayout compared the GDS and OASIS over 28 layers with no differences.
- All 10 Tiny Tapeout prechecks passed, including SG13CMOS5L KLayout
  DRC. This flow runs the full DRC through Tiny Tapeout and skips the
  separate LibreLane Magic and KLayout DRC steps.

### Reproduction in WSL

Run from the project root after the [local setup](../README.md).
A complete rebuild uses the following targets.

```sh
make verify
make hold-report
make power
python scripts/clock_inventory.py runs/wokwi
```

This run used the same steps in stages. A fresh synthesis, placement
and global route reproduced the netlist, physical database and DEF of
the combined packet prototype byte for byte at the global route
checkpoint. The initial detailed route and its extraction were reused
from that checkpoint. Both subsequent routing passes, final extraction
and physical checks were run for the selected design. Gate tests and
power workloads ran in disjoint groups against the same netlist.

The local build products are in `runs/wokwi/final`, `runs/wokwi/clock-checks`,
`test/output/holds`, `test/output/power`, `tt/precheck/reports` and
`tt_submission`. The earlier routed layout and its reports are backed
up in `.tools/packet-final/previous`. The local submission metadata
identifies the Git base revision. The working tree includes uncommitted
changes.
