# Original revision 4 physical verification and power

These measurements predate the [placement and SRAM routing update](placement.md).
The new layout uses the same RTL and 60 MHz clock. Implementation settings
and results below describe the original layout.

The dual packet design fits in **8 × 4 IHP tiles** and meets the **60 MHz**
constraint in each configured corner. Core utilization rose from
29.96% to 44.41% with the additional state and clock distribution.
Packet buffers use the same two 256 × 64 SRAMs.
The [programming guide](packets.md) describes the pinout and memory split.

## Extracted timing

LibreLane 3.1.0rc1 checked the ihp-sg13cmos5l layout at a 16.666 ns
clock period. The table gives worst slack in ns. Positive slack is timing margin.
The gating columns include every one of the 19 integrated clock gates.

| Corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Slow 1.08 V, 125 °C | +1.4596 | +0.0605 | +1.4596 | +1.1389 |
| Typical 1.20 V, 25 °C | +6.0675 | +0.3077 | +7.2406 | +0.6147 |
| Fast 1.32 V, −40 °C | +8.4735 | +0.0661 | +10.5534 | +0.3134 |

All three reports have zero setup and hold violations and zero negative
slack totals. The fast SRAM library is characterized at −55 °C. The other
SRAM temperatures match the standard cells. The IHP flow provides one
nominal extraction model, so all three analyses use the same routed SPEF.
[Signoff](../src/signoff.sdc) retains the standard 0.25 ns uncertainty,
0.95 and 1.05 timing derates and 20% I/O delays. The 0.415 ns
[transition target](../src/pnr.sdc) is for implementation only.

The first routed packet design missed slow setup by 1.917 ns.
The [channel](../src/protocol_channel.v) checks the packet resume address on
issue. The packet engine handles its own error exit. An active packet can
still be interrupted by WATCH. This keeps ordinary instruction fault logic
out of the control path to the packet registers. The [physical configuration](../src/config.json)
targets 53% placement density. The wire repair limits are 270 µm after
placement and 220 µm after global routing. The global route resizer
targets 1.45 ns of setup margin and 0.185 ns of hold margin.

| OpenROAD metric | [Revision 3](physical.md) | Revision 4 |
| --- | ---: | ---: |
| Core utilization | 29.9556% | 44.4086% |
| Sequential cells | 987 | 1,935 |
| Integrated clock gates | 15 | 19 |
| Clock buffers | 462 | 805 |
| SRAM macros | 2 | 2 |

After the timing change, the slow corner still reported a 0.7383 ns
transition on lane 0 SRAM DIN[0] against a 0.5952 ns limit. The
[driver sizing step](../scripts/sram_drive.tcl) looks for minimum-drive
AOI21 cells connected directly to SRAM data inputs. It replaced two
×1 cells with ×2 cells. Rerouting exposed a separate 0.6220 ns transition
on three write-mask pins sharing one driver. The final step also adds four
×2 buffers on directly connected OAI21 write-mask outputs, then legalizes
placement and updates routing. The results above include a new detailed
route and extraction. Slow-corner slew at the original DIN[0] input fell
to 0.4431 ns. The mask pins were all below 0.430 ns.

The existing ×8 clock input and ×2 downstream tree are retained.
Each channel adds a packet gate and a gated byte counter. The shared
parent gate still suppresses clocks while both channels are stopped.

## Verification

* The software suite passed 96 tests. Verilator lint, the Tiny Tapeout
  configuration and documentation checks passed.
* All 49 RTL tests passed, including four internal activity tests. The
  same 45 black-box cases passed at both synthesis and final routing.
  Gate simulations use functional IHP models with zero delay. Timing is
  checked separately with extracted parasitics.
* The [packet tests](../test/packet_checks.py) cover independently computed
  wire data, clock offsets, bad checksums and stuffing, a 1,518-byte
  Ethernet receive, memory bounds, FIFO stalls, cancellation, HID
  retries and an autonomous Ethernet exchange.
* The layout checks found zero routing, antenna, overlap, LVS, disconnected
  pin, slew, capacitance or fanout violations. Both power rails are
  connected. The Tiny Tapeout precheck passed all ten checks including
  KLayout SG13CMOS5L DRC.

The Tiny Tapeout flow runs the KLayout deck on the packaged GDS separately
from the LibreLane summary. Magic overlap checking and Netgen LVS ran in
LibreLane. No full Magic DRC was run. The rail check verifies connectivity.
Top-level voltage-source locations are unavailable, so the estimated IR drop
is unsuitable for package-level signoff.

## Power by workload

Estimated core power in mW at 60 MHz. Parentheses show the percentage
change from the same [revision 3 workload](power.md). Positive values mean
higher consumption. The final two measurements exercise the new engines.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Both stopped | 0.2205 (+27.8%) | 0.2777 (+17.1%) | 0.4458 (+5.5%) |
| TX wait | 0.4553 (+26.8%) | 0.5716 (+21.7%) | 0.8106 (+14.1%) |
| Pin guard | 0.4432 (+25.7%) | 0.5559 (+20.6%) | 0.7892 (+13.2%) |
| Capture | 0.9486 (+10.1%) | 1.1921 (+8.2%) | 1.5741 (+5.8%) |
| Deadline | 0.5800 (+18.5%) | 0.7266 (+15.0%) | 1.0010 (+10.1%) |
| Capture and deadline | 1.0872 (+8.7%) | 1.3644 (+7.1%) | 1.7879 (+5.0%) |
| PS/2 RX | 0.5685 (+18.5%) | 0.7118 (+15.0%) | 0.9824 (+10.0%) |
| Timed wait | 0.7407 (+15.3%) | 0.9304 (+12.6%) | 1.2529 (+9.0%) |
| UART TX | 0.7519 (+15.4%) | 0.9453 (+12.8%) | 1.2720 (+9.1%) |
| Pulse TX | 0.7804 (+15.2%) | 0.9801 (+12.6%) | 1.3152 (+9.2%) |
| SPI channel 0 | 0.7134 (+18.0%) | 0.8979 (+15.1%) | 1.2172 (+10.9%) |
| SPI channel 1 | 0.7247 (+18.6%) | 0.9112 (+15.8%) | 1.2335 (+11.6%) |
| Dual SPI | 0.9872 (+14.5%) | 1.2399 (+12.6%) | 1.6422 (+9.7%) |
| Dual USB data TX | 3.7882 | 4.7511 | 5.9743 |
| Dual Ethernet TX | 3.8593 | 4.8497 | 6.1127 |

With both channels stopped the typical estimate rose from 0.2371 to
0.2777 mW. Across the twelve existing active workloads and three corners
the increase ranges from 5.0% to 26.8%.

The [power bench](../test/power_tb.v) measures both lanes concurrently
for the new workloads. USB sends eight DATA0 bytes per lane over a
4,352-clock window. Ethernet sends a 60-byte body with preamble and FCS
over a 4,272-clock window including the interframe gap. The bench checks
pin enables and active duration. OpenSTA reads the routed netlist, SPEF
and the gate-level VCD. Activity covers every reported pin in each run.
These estimates include on-chip memory, clock distribution and leakage.
They exclude board loads, transceivers and host program loading.

## Reproduction and limits

Run `make setup-asic`, `make verify` and `make power` in WSL.
The local build used the same flow. Routing
resumed from the post-global-route timing repair checkpoint before
driver sizing, then from post-route STA for the final checks. Gate
simulation ran in disjoint groups on each netlist.
Build records identify the Git base revision. Rebuild from a committed
tree before submitting.

The USB example covers a small HID device and the Ethernet examples
target digital PHY interfaces. External timing, electrical compliance,
synchronizer reliability and hardware interoperability require bench tests.
Neither the testbench nor internal STA guarantees uninterrupted packet
service or protocol certification.
