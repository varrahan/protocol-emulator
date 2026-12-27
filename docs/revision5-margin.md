# Revision 5 at 200 ps fast-corner hold

Build `0084936` raises the minimum fast hold slack from **170.451 ps to 200.146 ps** over the previous Revision 5 hardware build `b98fc7d`. That is a 29.695 ps gain (+17.42%). Setup and hold minima improved at all three corners for the whole design, the clock enables as a group and both cross-channel FIFO directions. The limiting frequency rose from 68.079 to 68.468 MHz. The tile remains 6 × 4.

The predicted 0.146 ps excess above 200 ps is below practical model precision. The comparison uses the same three nominal-RC timing views as the previous build.

## How the layout changed

- A new extraction after the earlier hold repairs screens all 1,937 flip-flop data inputs and 40 clock enables. It found 336 register inputs and one enable below 200 ps. The placement pass inserted private ×1 buffers on those paths, preserving existing hold guards and keeping pin access clear of protected clock tracks.
- Five more private buffers protect the two FIFO captures and three paths affected by routing and clock changes. Seven stronger signal drivers recover setup on the SRAM read, output, FIFO and enable paths.
- Two single-load clock buffers feeding the lane 1 SRAM gates were bypassed. Their parent drivers now feed those gates directly. All 40 gates remain in place. The audit verifies the new connections and compares all 858 other clock routes with the prior pass.
- RTL, the floorplan, memory placement and timing constraints are unchanged.

The old fast limit, `lane0.partial[0]` to `lane0.partial[4]`, now has 208.141 ps of hold slack. The new limit is the feedback path on `lane0.stream.gaps[3]`. Slow setup is limited by `lane0.sram_hi/A_DOUT[5]` to `lane0.context_gate`. The previous limiting slow path from `lane0.sram_lo/A_DOUT[28]` now has 2.077135 ns.

## Extracted timing at 60 MHz

| Corner | Setup before → after (ns) | Hold before → after (ps) | Fmax before → after (MHz) |
|---|---:|---:|---:|
| Slow | 1.977274 → 2.060597 | 713.994 → 716.645 | 68.079 → 68.468 |
| Typical | 6.808207 → 6.908309 | 366.849 → 380.060 | 109.621 → 110.319 |
| Fast | 8.937719 → 9.014504 | 170.451 → 200.146 | 168.457 → 169.668 |

Setup and hold TNS are zero in every view. Register-to-register setup improved at every corner. Looking only at paths ending at a flip-flop D pin across all launch types, the fast setup minimum changed from 10.196676 to 10.195963 ns (−0.713 ps). This is below practical model precision. SRAM input setup and hold both improved at all corners.

| Path group | Slow before → after | Typical before → after | Fast before → after |
|---|---:|---:|---:|
| Enable setup (ns) | 1.977273 → 2.060597 | 7.543648 → 7.601368 | 10.391726 → 10.462857 |
| RX0 → TX1 setup (ns) | 11.446119 → 11.481045 | 13.293819 → 13.316534 | 14.352555 → 14.370645 |
| RX1 → TX0 setup (ns) | 12.175217 → 12.254356 | 13.751575 → 13.797425 | 14.650660 → 14.672335 |
| Enable hold (ps) | 1,053.978 → 1,117.012 | 482.928 → 524.760 | 192.550 → 220.887 |
| RX0 → TX1 hold (ps) | 1,398.907 → 1,491.088 | 769.633 → 827.673 | 405.211 → 443.967 |
| RX1 → TX0 hold (ps) | 1,735.201 → 1,819.352 | 988.274 → 1,040.536 | 597.566 → 631.483 |

These are the worst slacks across 40 clock enables and 72 FIFO destinations per direction. Each FIFO check starts only at the other channel's eight RX front registers. Whole-design metrics use full precision. Printed path reports can differ in the last digit.

The clock period is 16.666 ns with 250 ps uncertainty, 20% I/O delay and 0.95/1.05 early/late timing derates. The slow view uses 1.08 V at 125 °C, typical uses 1.20 V at 25 °C, and fast uses 1.32 V at −40 °C for logic and −55 °C for SRAM. No additional interconnect corners were evaluated.

## Area

| Metric | Previous | New |
|---|---:|---:|
| Footprint | 6 × 4 | 6 × 4 |
| Dimensions (µm) | 1,289.28 × 710.64 | 1,289.28 × 710.64 |
| Standard cells (µm²) | 307,084 | 309,567 |
| SRAM (µm²) | 197,954 | 197,954 |
| Total placed area (µm²) | 505,038 | 507,521 |
| Core utilization | 55.9650% | 56.2402% |
| Clock buffers / gates | 821 / 40 | 819 / 40 |

The added buffers and driver changes cost a net 2,483 µm² (+0.492% placed area). Die area stays at 916,213.9392 µm².

## Estimated power

The [51 matched estimates](revision5-margin-power.csv) weight 17 workloads at three corners equally. USB and Ethernet average TX and RX. The active bridge is a separate run. Total includes leakage.

| Workload or corner | Dynamic before → after (µW) | Change | Total before → after (µW) |
|---|---:|---:|---:|
| All cases | 685.236 → 680.206 | −0.734% | 731.122 → 725.919 |
| Slow | 538.588 → 534.639 | −0.733% | 565.145 → 561.349 |
| Typical | 674.321 → 669.335 | −0.739% | 699.278 → 694.165 |
| Fast | 842.801 → 836.644 | −0.730% | 928.943 → 922.244 |
| USB | 739.897 → 734.628 | −0.712% | 785.769 → 780.328 |
| Ethernet | 1,079.559 → 1,074.558 | −0.463% | 1,125.441 → 1,120.268 |
| UART → SPI | 703.085 → 697.675 | −0.770% | 748.989 → 743.406 |

Dynamic power fell in all 51 cases. Total power fell in 50. In the slow-corner stopped case, leakage increased by 0.154 µW and dynamic fell by 0.003 µW, taking total power from 138.046 to 138.198 µW (+0.109%). Mean leakage fell from 45.886 to 45.713 µW. Mean internal power moved from 486.325 to 484.157 µW and switching from 198.911 to 196.049 µW.

The clock network accounts for the power savings. Its mean total power fell from 305.886 to 300.543 µW, offsetting a 0.142 µW rise in combinational power. The timing and count of all 40 gated clocks matched the previous build in every replay.

Against the original 6 × 4 tile `b87ac31`, the dynamic reductions are 2.68% overall, 4.04% for USB and 2.63% for Ethernet. Estimates use gate-level activity, extracted capacitance, propagated SRAM read activity and sampled access energy. They exclude program loading, prefill, delay-dependent glitches, pads and board losses. Sub-microwatt differences are too small to establish a measurable change on silicon.

## Verification

- Ran a clean `make verify` at `0084936`. The synthesized netlist, first route, regrouped layout and earlier FIFO and fast hold repairs matched `b98fc7d`. The first extraction matched after excluding the date. Resolved constraints matched at every corner.
- Passed 154 tooling tests, 264 FIFO cases, 59 RTL tests, five bridge tests, the packet-gating SAT proof and 53 tests each on the post-synthesis and final gate-level netlists.
- Passed routing, power connectivity, antenna, overlap, LVS, timing and all 10 Tiny Tapeout prechecks including KLayout DRC. GDS and OASIS geometry matched on 28 layers at zero coordinate tolerance.
- Replayed both builds, compared external traces and SRAM activity and checked all 40 gated clocks across the 17 workloads and the bridge. The active 2 Mbaud UART to 5 MHz SPI bridge preserved all 256 bytes in order over 76,960 cycles. All eight bridge signal traces matched.
