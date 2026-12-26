# Revision 5 fast-corner hold on the 6 × 4 tile

Build `b98fc7d` raises minimum fast hold from **155.062 to 170.451 ps** (+15.389 ps, +9.92%) over Revision 5 build `ddacf56`. The 60 MHz setup margin and all clock-enable and cross-channel FIFO setup and hold minima were preserved or improved. The change costs 127 µm² of standard cells inside the same tile. Estimated power is effectively unchanged.

## What changed

The original limiting path from `lane0.stream.state[3]` to `lane0.stream.literal[14]` now has 193.422 ps of hold slack. The new limit is `lane0.partial[0]` to `lane0.partial[4]`. Of 1,937 flip-flop data inputs and 296 SRAM pins checked independently, 16 had less than 170 ps of fast hold before this pass. None do now.

The last routing pass adds a private ×1 buffer on each of those 16 short paths and one more on `lane1.txq.data[5][0]` to protect FIFO hold. Two existing signal drivers (`fanout678` and `fanout936`) move from ×1 to ×2 for enable and FIFO setup. The router can shorten one synchronizer clock branch. The remaining 861 clock routes stay fixed. The spacer planner skips sites occupied by the new buffers.

No RTL, clock gating logic, SRAM placement or timing constraints changed. The layout checks require at least 170 ps of fast hold, check that only the intended physical edits were made and enforce the previous enable and FIFO setup and hold minima at each corner.

## Extracted timing at 60 MHz

| Corner | Setup before → after (ns) | Hold before → after (ps) | Fmax before → after (MHz) |
|---|---:|---:|---:|
| Slow | 1.977274 → 1.977274 | 713.994 → 713.994 | 68.0794 → 68.0794 |
| Typical | 6.808207 → 6.808207 | 361.649 → 366.849 | 109.6208 → 109.6208 |
| Fast | 8.937719 → 8.937719 | 155.062 → 170.451 | 168.4563 → 168.4565 |

Setup and hold TNS are zero at each corner. Slow setup is still limited by `lane0.sram_lo/A_DOUT[28]` to `lane0.context_gate`. The timing tool's register-to-register setup minimum rose from 10.954173 to 10.954258 ns at fast and stayed unchanged at typical and slow.

| Path group | Slow before → after | Typical before → after | Fast before → after |
|---|---:|---:|---:|
| Enable hold (ps) | 1,053.904 → 1,053.978 | 482.878 → 482.928 | 192.521 → 192.550 |
| RX0 → TX1 hold (ps) | 1,317.771 → 1,398.907 | 718.128 → 769.633 | 370.230 → 405.211 |
| RX1 → TX0 hold (ps) | 1,735.201 → 1,735.201 | 988.274 → 988.274 | 597.566 → 597.566 |
| Enable setup (ns) | 1.977273 → 1.977273 | 7.543648 → 7.543648 | 10.344476 → 10.391726 |
| RX0 → TX1 setup (ns) | 11.302983 → 11.446119 | 13.203632 → 13.293819 | 14.298837 → 14.352555 |
| RX1 → TX0 setup (ns) | 12.175217 → 12.175217 | 13.751575 → 13.751575 | 14.650660 → 14.650660 |

These are group minima across 40 clock gates and 72 FIFO destinations per direction. Each FIFO check launches only from the other channel's eight RX front registers. Whole-design metrics use full precision. Independent path reports can differ in the final digit.

Some individual setup paths moved. Across all launch types into flip-flop D pins, the fast setup minimum changed from 10.196841 to 10.196676 ns (−0.165 ps). The minimum setup at SRAM inputs moved by −0.004 ps at slow and −0.003 ps at typical. These changes are below practical model precision.

Both builds use a 16.666 ns period, 250 ps uncertainty, 20% I/O delays and 0.95/1.05 early/late derates. The three configured views use nominal extracted RC. Slow uses 1.08 V at 125 °C, typical uses 1.20 V at 25 °C and fast uses 1.32 V at −40 °C for logic and −55 °C for SRAM. Additional RC corners were outside this comparison.

## Area

| Metric | Prior | New |
|---|---:|---:|
| Tile | 6 × 4 | 6 × 4 |
| Width × height (µm) | 1,289.28 × 710.64 | 1,289.28 × 710.64 |
| Standard cells (µm²) | 306,957 | 307,084 |
| SRAM (µm²) | 197,954 | 197,954 |
| Placed area (µm²) | 504,911 | 505,038 |
| Core utilization | 55.9509% | 55.9650% |
| Clock buffers / integrated gates | 821 / 40 | 821 / 40 |

Placed area grew 0.025%. Die area remains 916,213.9392 µm².

## Power

The [51 matched estimates](revision5-fast-power.csv) weight 17 workloads at three corners equally. USB and Ethernet each average their TX and RX cases. The UART-to-SPI bridge is a separate active workload. Total includes leakage.

| Workload or corner | Dynamic before → after (µW) | Total before → after (µW) |
|---|---:|---:|
| All cases | 685.265 → 685.236 | 731.159 → 731.122 |
| Slow | 538.610 → 538.588 | 565.159 → 565.145 |
| Typical | 674.348 → 674.321 | 699.311 → 699.278 |
| Fast | 842.838 → 842.801 | 929.007 → 928.943 |
| USB | 739.929 → 739.897 | 785.809 → 785.769 |
| Ethernet | 1,079.564 → 1,079.559 | 1,125.454 → 1,125.441 |
| UART → SPI | 703.111 → 703.085 | 749.023 → 748.989 |

Dynamic power fell slightly in all 51 cases. Total power fell in 49 cases. The two increases were slow-corner Ethernet frame TX (+0.0039 µW) and RX (+0.0065 µW). Mean leakage changed from 45.894 to 45.886 µW. Mean switching power moved from 198.941 to 198.911 µW and internal power from 486.324 to 486.325 µW.

Dynamic savings against the earlier 6 × 4 tile `b87ac31` remain 1.96% overall, 3.35% for USB and 2.18% for Ethernet.

These estimates use gate-level activity, extracted capacitance, propagated SRAM read activity and sampled memory access energy. They exclude program loading, prefill, delay-dependent glitches, pads and board losses. Sub-microwatt differences are too small to infer a measurable change on silicon.

## Verification

- Ran `make verify` from scratch on `b98fc7d`. The synthesized netlist, first route, regrouped layout and recovered layout matched `ddacf56`. Initial extraction matched excluding the date, and resolved timing constraints matched in all three views.
- Passed 148 tooling tests, 264 FIFO cases, 59 RTL tests, five bridge tests, formal packet-gating checks and 53 tests each on the post-synthesis and final gate-level netlists.
- Passed power connectivity, routing, antenna, overlap, LVS and timing checks and all 10 Tiny Tapeout prechecks, including KLayout DRC. GDS and OASIS geometry matched on 28 layers at zero coordinate tolerance.
- Replayed both layouts, compared external traces and SRAM activity, and checked all 40 gated clocks across 17 workloads and the bridge. The 2 Mbaud UART to 5 MHz SPI bridge preserved 256 bytes in order over 76,960 cycles. All eight bridge signal traces matched.
