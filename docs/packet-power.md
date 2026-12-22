# USB and Ethernet packet power at 60 MHz

The [four-bank implementation](packet-banks.md) supersedes this study.
Here, “current” refers to the earlier 809-buffer layout.

**Gate the descriptor, byte, result and symbol registers separately.**
In an isolated 8 × 4 routed prototype this cut estimated whole-chip
power by **57.1–68.8%** across all 12 packet workload and PVT combinations.
The prototype met 60 MHz at all three configured IHP corners. The
[current trimmed layout](clock-trim.md), RTL and submission are unchanged.

| Typical PVT, two lanes | Current, mW | Control, mW | Prototype, mW | Saving vs current |
| --- | ---: | ---: | ---: | ---: |
| Low-speed USB TX | 3.641 | 3.659 | 1.145 | 68.56% |
| Low-speed USB RX | 3.623 | 3.642 | 1.139 | 68.55% |
| Ethernet TX | 3.733 | 3.752 | 1.420 | 61.97% |
| Ethernet RX | 3.264 | 3.283 | 1.341 | 58.93% |

Current is the 809-buffer build with selective hold pruning and clock
trimming. The control uses the same RTL, extracted after the initial
detailed route and antenna repair. The prototype uses that same stage,
with the SRAM clock taps adapted to its new clock tree. Both research
layouts include normal hold repair and omit the two later optimizations.
Their comparison shows **57.3–69.0%** packet savings at matched stages.

**Integration tradeoff.** With equal time in each of the 13 other
workloads, typical power rises from 0.781 to 0.813 mW versus current
(+4.07%), and from 0.807 to 0.813 mW versus the matched control (+0.71%).
All 39 non-packet comparisons against current draw more, by 0.15–5.18%.
The stopped case changes by just 0.62 µW at typical PVT. See the
[17 workloads at all three corners](packet-power.csv). Positive values
in the saving columns indicate lower power.

The recommendation is to integrate the four banks first and tune the
shared clock branches again before replacing the current layout.
At typical PVT, the four packet cases save an average 2.304 mW and the
other cases cost 0.0318 mW more. With equal time per case within each
group, the prototype breaks even at about **1.36% of time in dual-lane
packet workloads**. Real traffic, single-lane use and idle time change
that threshold.

## What draws power in the current chip

Both lanes run the same workload. At 60 MHz, low-speed USB takes 40 clocks
per bit and 10 Mbit/s Manchester Ethernet takes six. The parent packet clock
stays live for line timing and input sampling. It also clocks 335 flip-flops
per lane, including the descriptor, byte buffers and last result. Holding D
constant still dissipates internal clock power in a flip-flop. The buffers
driving its clock pin also continue to switch.

| Current design at typical PVT, µW | USB TX | USB RX | Ethernet TX | Ethernet RX |
| --- | ---: | ---: | ---: | ---: |
| Parent packet clock distribution | 868 | 867 | 847 | 708 |
| Descriptor and setup, 208 bits | 678 | 673 | 660 | 546 |
| Byte storage and addressing, 146 bits | 482 | 472 | 470 | 386 |
| Shift, phase and running CRC, 138 bits | 462 | 457 | 467 | 400 |
| Cycle control and timers, 92 bits | 309 | 309 | 300 | 249 |
| Result and receive metadata, 86 bits | 270 | 276 | 264 | 222 |
| **Subtotal as share of chip power** | **84.3%** | **84.3%** | **80.6%** | **76.9%** |
| Two SRAM macros, outside subtotal | 8.8 | 7.5 | 38.3 | 24.8 |

These are disjoint groups of cells across both lanes. The distribution
row covers buffers and dummy loads below the parent gates, stopping at
each child gate. The subtotal excludes the gates themselves, shared
upstream clocks, existing child trees and combinational logic. No estimate
of which combinational cells belong to a packet engine is needed.

Three observations explain the priority.

- The 86 result bits make **zero transitions** in both TX traces. They
  still consume 270 µW on USB and 264 µW on Ethernet. On RX they make
  just 14 and 12 transitions respectively.
- The two 43-bit `arg` registers alone use 278 µW on USB TX and 271 µW
  on Ethernet TX. The two running CRC registers use 217 and 231 µW.
  CRC is important, but a faster arithmetic implementation would leave
  the cost of clocking the descriptor in place.
- The four existing CRC configuration clocks per lane have zero active
  edges in all four windows. Together with the separate count tree,
  those registers, gates and buffers use only 10–12 µW per chip.

## How to gate the packet engine

Use four additional IHP `lgcp_1` integrated clock gates below each
`packet_gate`. The prototype keeps the same [packet interface](packets.md),
one 60 MHz source, two SRAMs and 1,935 flip-flops. It changes the
whole-chip gate count from 27 to 35. The original nonblocking state
updates become a common next-state calculation with hold defaults.
Each bank samples that result only when its own write event is possible.

| Registers per lane | Events that need the clock |
| --- | --- |
| Setup, 104 | Descriptor issue and CONFIG or POLY decode |
| Byte path, 73 | Decode, SRAM read or write, read pipeline return, receive byte advance |
| Result, 43 | Issue, decode, check, validate, GET, collision, sampled end of received PID |
| Symbol, 69 | Decode, check, transmit bit tick or receive sample, including stuffing |
| Remaining parent, 46 | State, countdowns, pin timing, queue flags and abort control |

Reset opens all four banks. Cancel resets the parent control state.
It preserves the four banks unless reset is also active. The separate
count gate and four configuration gates retain their original behavior.
The parent keeps running during receive waits, so asynchronous input
detection and Manchester half-bit changes retain their original timing.

### Measured rising edges per lane

| Clock | USB TX | USB RX | Ethernet TX | Ethernet RX |
| --- | ---: | ---: | ---: | ---: |
| System | 4,352 | 4,352 | 4,272 | 4,272 |
| Parent packet, both designs | 4,346 | 4,339 | 4,163 | 3,477 |
| Prototype setup | 5 | 3 | 18 | 3 |
| Prototype byte path | 28 | 22 | 197 | 130 |
| Prototype result | 11 | 7 | 50 | 6 |
| Prototype symbol | 111 | 106 | 610 | 579 |
| Existing byte count | 12 | 12 | 77 | 66 |

The counts match between lanes. A symbol tick can update the CRC,
the shifter and framing state together. Ethernet has more such ticks
and more byte transfers, so the gated engine saves a smaller fraction
there. Each window has a fixed duration and the same number of packets
before and after gating. The percentage power saving also gives the
percentage energy saving for that window.

## What changes in the routed clock tree

The control has 238 buffers below the two parent packet gates, counting
up to the existing child gates. The prototype splits the same number
into **60 parent buffers and 178 child buffers** for the four new banks
per lane. Most of those buffers now switch only on useful cycles.
The complete layout moves from 811 to 802 clock buffers and from 5,299
to 5,139 timing repair cells relative to the matched control.

| Typical PVT, µW | USB TX control | USB TX prototype | Ethernet TX control | Ethernet TX prototype |
| --- | ---: | ---: | ---: | ---: |
| Same 670 packet flip-flops | 2,201 | 326 | 2,161 | 412 |
| Parent distribution | 868 | 209 | 847 | 204 |
| Distribution below eight new gates | 0 | 7 | 0 | 38 |
| Eight new gates | 0 | 8 | 0 | 9 |
| Shared core distribution | 182 | 199 | 182 | 199 |

The two running CRC registers now use 6 µW on USB TX and 45 µW on
Ethernet TX. The largest remaining packet register group is the
cycle control and timers, at 307 and 299 µW respectively.

Clock power also explains most of the cost outside the packet tests.
The shared core tree grew from 63 to 71 buffers versus the control,
including an increase from 43 to 53 balancing stages. Across the other
13 cases the OpenSTA clock category accounts for 27.4 of the 31.8 µW
typical increase versus current. Recompute the safe bypass and drive
changes from the new tree. Reusing the old instance list would miss
the change in topology.

## Extracted timing and verification

The prototype uses the project's 16.666 ns period, 250 ps uncertainty,
20% I/O delays, 0.95/1.05 derates and nominal extracted interconnect.
The fast SRAM view uses −55 °C. Gate columns are the worst enable checks
over all 35 integrated gates at that corner.

| Logic corner | Setup, ns | Hold, ps | Gate setup, ns | Gate hold, ps |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | +2.180 | +194.6 | +2.466 | +1,274.5 |
| Typical, 1.20 V, 25 °C | +6.975 | +254.7 | +7.845 | +679.2 |
| Fast, 1.32 V, −40 °C | +9.068 | +91.6 | +10.868 | +356.4 |

Setup and hold total negative slack are zero. The eight new enables
alone have at least 3.627 ns setup and 372 ps hold. The slow setup
limit is the lane 0 SRAM data output bit 7 to `rx[6]`. Six fast-corner
register destinations are below 110 ps, including two packet paths
that deserve protection when reapplying the pruning and trimming steps.

| Fast-corner path | Hold slack |
| --- | ---: |
| `lane1.stream.poly[27]` → `lane1.stream.crc[27]` | +91.571 ps |
| `lane0.stream.total[4]` → `lane0.packet_size[4]` | +107.700 ps |

The [110 ps guard](clock-trim.md) applies to destinations affected by
pruning. This trial did no such pruning. Exclude vulnerable endpoints
and recheck the guard after routing any changes to clock latency.

- Both RTL variants passed the 51-test suite. All 46 functional
  gate-level tests passed on the four-bank routed netlist. Across all
  four packet windows the I/O changes and 1,927 registers with stable
  signal names matched the current layout at every recorded timestamp.
  Eight synthesis-generated Q names differed and were excluded.
- A Yosys SAT check verified that no disabled bank needs to change
  value. It checked the reset and inductive step of the phase invariant
  for CHECK, ARM_RX and SAMPLE with arbitrary inputs, then checked all
  bank writes under that invariant. Deleting the transmit tick from the
  symbol enable produced a counterexample. This checks enable coverage,
  with timing and simulation checked separately.
- The routed prototype passed OpenROAD routing DRC, antenna, slew,
  capacitance and fanout checks. No connected nets lacked parasitic
  annotation after filtering unused outputs. Physical verification for
  release, including GDS DRC, LVS and Tiny Tapeout precheck, remains
  outstanding for this prototype.

## Next experiment with three counters

The remaining 46 parent bits include 8-bit `cooldown`, 8-bit `zero_time`
and 7-bit `gaps`. These three counters consume **144 µW on USB TX**
and **141 µW on Ethernet TX** in the four-bank prototype. The line
timer `ticks` remains necessary every cycle.

A second design puts `cooldown` and `zero_time` on the result gate and
`gaps` on the symbol gate, reducing the parent to 23 bits per lane without
adding more gates. The first gate must also cover a nonzero cooldown on
cancel, USB line-zero detection, SE0 and the end of the tail. The second
must include gap ticks. USB RX then clocks the enlarged result bank 207
times instead of seven. The saving below already includes those extra
pulses.

| Typical PVT, **global-route estimates only** | Four banks, mW | With counters, mW | Further saving |
| --- | ---: | ---: | ---: |
| USB TX | 1.031 | 0.867 | 15.9% |
| USB RX | 1.026 | 0.876 | 14.6% |
| Ethernet TX | 1.287 | 1.141 | 11.4% |
| Ethernet RX | 1.210 | 1.071 | 11.5% |

The changed placement generated a different shared clock tree. The
counter trial retains the private SRAM advances and leaves shared taps
intact. The first version exceeded the slow slew limit on
`lane0.sram/A_ADDR[0]` by 69.9 ps. An extra ×2 buffer isolated the
single-size A22OI driver but left only 2.3 ps fast hold slack. A
`dlygate4sd3_1` before the buffer restored the worst estimated hold slack
to 65.6 ps. Estimated worst setup slack was +3.705 ns. All three corners
passed this preliminary timing and electrical screen.

The [global-route comparisons](packet-power-screen.csv) use estimated
parasitics for every column. The deltas include placement and clock-tree
changes. Apply them only within that table. The counter trial still needs
detailed routing and extraction before its margins or savings can be
used for a tapeout decision.

## How the comparison was made

- Both lanes transmit the [standard power programs](../test/power_program.py).
  USB sends one stuffed DATA0 packet with eight data bytes per lane over
  4,352 clocks, including 4,240 driven clocks. Ethernet sends a 60-byte
  frame before FCS, plus preamble, delimiter and FCS, over 4,272 clocks,
  including 3,456 driven clocks. Measurement excludes host programming
  and includes descriptor execution, data stores and the gap.
- The mirrored RX tests use the [reference encoders](../test/packet_checks.py)
  on both lanes, with 16 clocks of initial idle, the same data and window
  lengths, and idle padding. They check no output drive, completion, zero
  error status and lengths of 8 and 60 bytes. Ethernet RX has more idle
  time than Ethernet TX. Compare each case with its own baseline.
- Gate-level Icarus simulations use functional cell models. OpenSTA reads
  the flat netlist, Liberty, post-route SDC, nominal SPEF and each VCD at
  `power_tb/dut`. Every packet activity report has zero unannotated pins.
  Whole-chip totals use `report_power`, including leakage. These are
  activity-based estimates for the digital macro. Physical I/O, external
  transceivers, board power and delay-induced glitches are outside the model.
- For attribution, sum `report_power -instances [get_cells *]` by tracing
  clock inputs upstream through the [clock tree](../scripts/clock_trim.py)
  to the nearest gate. Assign packet registers by their Q signal names
  across both lanes. The [breakdown CSV](packet-power-banks.csv) has
  two views of the same total. Sequential through macro follow OpenSTA.
  Setup through remaining cells partition the instances by function.
  The rounding column reconciles per-instance and aggregate summation.
  Adding both views would double count power.
