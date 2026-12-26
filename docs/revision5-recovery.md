# Revision 5 hold recovery on the low-power 6 × 4 tile

Revision 5 build `ddacf56` recovers clock-enable and FIFO hold at all three configured corners. It keeps the 6 × 4 footprint and the dynamic savings. The limiting slow corner supports 68.079 MHz with 1.97727 ns of setup slack at the 60 MHz constraint.

The comparison uses the low-power build `4eae17a` as the baseline. The recovery targets are the corresponding hold minima of the earlier 6 × 4 build `b87ac31`, before clock regrouping. Both references use the same RTL and timing constraints as the recovered build.

## Hold slack

All values are worst slack in ps. Each enable result covers 40 integrated gates. Each direction uses the peer's eight RX front registers as the launch set and checks all 64 TX storage bits and eight TX head bits. Restricting the launch set keeps unrelated TX feedback out of the FIFO results.

| Corner | Path | Low-power baseline | Recovery target | Recovered | Gain over baseline |
|---|---|---:|---:|---:|---:|
| Fast | Clock enable | 172.125 | 184.216 | 192.521 | 20.396 |
| Fast | RX0 → TX1 | 335.000 | 335.728 | 370.230 | 35.230 |
| Fast | RX1 → TX0 | 562.139 | 562.739 | 597.566 | 35.427 |
| Typical | Clock enable | 446.612 | 467.617 | 482.878 | 36.266 |
| Typical | RX0 → TX1 | 666.010 | 667.327 | 718.128 | 52.118 |
| Typical | RX1 → TX0 | 936.479 | 937.421 | 988.274 | 51.795 |
| Slow | Clock enable | 999.874 | 1,037.710 | 1,053.904 | 54.030 |
| Slow | RX0 → TX1 | 1,236.450 | 1,239.008 | 1,317.771 | 81.321 |
| Slow | RX1 → TX0 | 1,652.445 | 1,653.830 | 1,735.201 | 82.756 |

### What changed

The flow starts from the regrouped route. It reduces two ×4 data drivers to ×1 and ×2 on the path from `pin_sync[7]` to `interface_gate/GATE`. The extra delay moves the limiting enable to `pin_sync[4]` at all corners. Each short FIFO capture gets a private ×1 data buffer, at `lane1.txq.data[5][0]` and `lane0.txq.data[3][4]`. Nine existing clock routes are held fixed during detailed routing to protect launch and capture skew. The primary clock, clock topology and all existing placement sites stay intact.

The ECO is specific to this placement. The planner checks the mapped cells and capture names. The final audit checks the changed signal connections, the preserved clock geometry and the hold limits above. Revisit the selected branches and legal buffer sites if placement or synthesis changes.

## Timing at 60 MHz

| Corner | Setup before (ns) | Setup after (ns) | Hold before (ps) | Hold after (ps) | Fmax before (MHz) | Fmax after (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 1.977249 | 1.977274 | 713.812 | 713.994 | 68.0793 | 68.0794 |
| Typical | 6.806401 | 6.808207 | 361.649 | 361.649 | 109.6206 | 109.6208 |
| Fast | 8.936582 | 8.937719 | 155.062 | 155.062 | 168.4554 | 168.4563 |

Setup and hold total negative slack are zero in every view. The worst slow path still runs from `lane0.sram_lo/A_DOUT[28]` to `lane0.context_gate`. The worst fast hold path remains `lane0.stream.state[3]` to `lane0.stream.literal[14]`. It is independent of the enable and FIFO repairs.

| Setup group (ns) | Slow before → after | Typical before → after | Fast before → after |
|---|---:|---:|---:|
| Clock enable | 1.977249 → 1.977273 | 7.543631 → 7.543648 | 10.344295 → 10.344476 |
| RX0 → TX1 | 11.302687 → 11.302983 | 13.203447 → 13.203632 | 14.298714 → 14.298837 |
| RX1 → TX0 | 12.174921 → 12.175217 | 13.751371 → 13.751575 | 14.650512 → 14.650660 |

All three setup groups retain their margins. The separate fast register-to-register setup minimum moved from 10.954214 to 10.954173 ns, a 0.041 ps decrease. The whole-design table uses the flow's full-precision metrics. Printed path slacks can differ in the last digit. Sub-picosecond changes are below practical model precision.

The clock period remains 16.666 ns with 250 ps uncertainty, 20% I/O delays and 0.95/1.05 early/late derates. The slow view uses 1.08 V at 125 °C, typical uses 1.20 V at 25 °C and fast uses 1.32 V at −40 °C for logic and −55 °C for SRAM. All three use nominal extracted RC. No additional interconnect corners were evaluated.

## Area

| Metric | Baseline | Recovered |
|---|---:|---:|
| Footprint | 6 × 4 | 6 × 4 |
| Dimensions (µm) | 1,289.28 × 710.64 | 1,289.28 × 710.64 |
| Standard cells (µm²) | 306,955 | 306,957 |
| SRAM (µm²) | 197,954 | 197,954 |
| Total placed area (µm²) | 504,909 | 504,911 |
| Core utilization | 55.9507% | 55.9509% |
| Clock buffers / integrated gates | 821 / 40 | 821 / 40 |

The two new buffers and two downsizes cost 1.8144 µm² by library area, consistent with the 2 µm² difference between rounded reports. Die area is unchanged at 916,213.9392 µm².

## Power

The [matched power data](revision5-recovery-power.csv) covers 17 workloads at three corners. Each case has equal weight in the mean. USB averages data TX and RX. Ethernet averages frame TX and RX. The final row is a separate active bridge test.

| Workload or corner | Dynamic before (µW) | Dynamic after (µW) | Change | Total before (µW) | Total after (µW) |
|---|---:|---:|---:|---:|---:|
| All 51 cases | 685.480 | 685.265 | −0.031% | 731.375 | 731.159 |
| Slow | 538.773 | 538.610 | −0.030% | 565.324 | 565.159 |
| Typical | 674.553 | 674.348 | −0.030% | 699.517 | 699.311 |
| Fast | 843.112 | 842.838 | −0.033% | 929.283 | 929.007 |
| USB | 740.195 | 739.929 | −0.036% | 786.077 | 785.809 |
| Ethernet | 1,079.813 | 1,079.564 | −0.023% | 1,125.705 | 1,125.454 |
| UART → SPI | 703.307 | 703.111 | −0.028% | 749.221 | 749.023 |

Every matched case has lower estimated dynamic and total power. Mean leakage moved from 45.895 to 45.894 µW. Mean switching power moved from 199.144 to 198.941 µW and internal power from 486.335 to 486.324 µW. Extracted clock-net capacitance across 861 nets moved from 14.1657 to 14.1615 pF. The small changes indicate retention of the prior savings. Relative to `b87ac31`, dynamic power is down 1.96% overall, 3.35% for USB and 2.18% for Ethernet.

The estimates combine functional gate activity, extracted capacitance, propagated SRAM read activity and sampled access energy. They exclude loading, prefill, delay-dependent glitches, pads and board losses. Model differences of a fraction of a microwatt do not establish a measurable silicon improvement.

## Verification

- Ran the full `make verify` sequence. A host restart interrupted step 58. LibreLane resumed at `Project.RouteRecovery` from the complete step 57 state. The configuration and input state matched the interrupted run byte for byte. The resulting routed DEF and netlist also matched the selected trial. All downstream checks used that route.
- The first route, regrouped layout and synthesized netlist matched `4eae17a`. The first extraction matched after excluding its timestamp. The resolved timing constraints matched at all corners.
- Passed 143 tooling tests, 264 FIFO cases, 59 RTL tests, five bridge tests, formal packet-gating checks and 53 tests each on the synthesized and final gate-level netlists.
- Passed layout, power connectivity, antenna, LVS, timing and all 10 Tiny Tapeout prechecks including KLayout DRC. GDS and OASIS matched on 28 layers at zero coordinate tolerance.
- Replayed both layouts, matched SRAM activity and external traces and checked all 40 gated clocks across 17 workloads plus the bridge. The active 2 Mbaud UART to 5 MHz SPI run preserved all 256 bytes in order over 76,960 cycles. All eight bridge signal traces matched.
