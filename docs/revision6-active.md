# Revision 6 active power fix at 60 MHz

**The 14 active workloads now average 872.258 µW, 2.27% below Revision 5 with the same Ethernet interface.** The [first Revision 6 layout](revision6.md) averaged 927.044 µW, a 3.87% increase. Stable TX and pin waits now save 43.64% against Revision 5. All six 50% duty setup and hold margins improved over the first Revision 6 layout.

## What changed

The regression was concentrated in clock distribution. Of the 34.539 µW increase, 31.726 µW was in OpenSTA's Clock group. The single `waiting` register had a private chain of 21 buffers. The chain consumed 21.69 µW in the typical UART replay alone. The shared core branch also used several large drivers to balance gated loads and the falling-edge Ethernet paths.

[The clock edit](../scripts/active_clock.py) taps the same gated clock upstream for `waiting`, rebalances the two lanes, shortens the packet and primary clock branches and reduces six drive strengths. It removes 49 buffers in total, taking the tree from 859 to 810. The same UART replay puts the core branch at 124.3 µW, down from 173.4 µW and below Revision 5's 129.3 µW. The active mean for the full Clock group fell from 426.527 to 371.426 µW, against 394.801 µW in Revision 5.

The RTL, wake masks, clock gate logic, synchronizers and protocol timing are unchanged. The flow verifies all 20 changed connections against the plan and compares the entire unpowered netlist before hold repair. It rejects clock domain changes and unplanned edits. Rerouting and extracting before hold repair exposed the short paths created by the new skew. The final repair protects 855 clock routes and places 1,314 local hold buffers at 801 inputs, up from 643 buffers. Excluding fill, standard cells and SRAM occupy 520,106 µm², up 0.86% from 515,663 µm². Core utilization is 57.63% on the same 6 × 4 tile.

## Post-route power

The primary control is [merged Revision 5](main-signoff.md) at `e16d63a`, which has the same falling-edge SNI outputs. Each entry is an equal-weight mean of the [per-workload estimates](revision6-active-power.csv) across slow, typical and fast. Percentages use ratios of means. The 14 active cases exclude stopped, TX wait, pin wait and the three long-gap UART cases. The first 17 cases exclude only those UART cases.

| Workload set | Merged 5 (µW) | Initial 6 (µW) | Revised 6 (µW) | Change vs merged 5 |
|---|---:|---:|---:|---:|
| Active, 42 pairs | 892.505 | 927.044 | 872.258 | −2.27% |
| Stable TX and pin waits | 359.534 | 206.444 | 202.649 | −43.64% |
| Stopped | 201.045 | 196.774 | 193.039 | −3.98% |
| Long-gap UART receive | 407.066 | 285.929 | 273.238 | −32.88% |
| First 17 workloads | 789.129 | 799.311 | 753.526 | −4.51% |
| All 20 workloads | 731.819 | 722.303 | 681.483 | −6.88% |

The active mean improves by 2.13% at slow, 2.34% at typical and 2.30% at fast. Mean active dynamic power drops from 846.964 to 827.222 µW (−2.33%). The stock OpenSTA active estimate drops 2.28%. All 60 measurements improve over initial Revision 6, including each idle case.

**One workload still costs more than merged Revision 5.** Simultaneous pulse capture and an armed guard (`combined`) keep the core active for all 4,096 cycles. The Clock group at typical draws 468.34 µW against 463.05 µW. Total power is 0.44%, 0.32% and 0.21% higher at slow, typical and fast respectively. The other 57 pairs improve. The audit's opposing 1% SRAM clock-energy perturbation and pin bounds leave 56 clear wins, with slow `ether_frame` within 0.05 µW of break-even.

The [original pre-SNI Revision 5](revision5-margin.md) at `0084936` is a separate reference. Against that archived control, revised active power remains 5.91% higher, stable waits are 34.92% lower and the all-workload mean is 1.64% higher. The reported 3.87% regression used the merged Ethernet design.

Both current layouts were replayed with the same stimulus and each layout's own netlist and nominal SPEF. The fresh Revision 5 stock and SRAM energy tables match the archived control byte for byte. [Clock pulse counts](revision6-clocks.csv) match initial Revision 6 for every workload. The core still runs for only two cycles out of 1,024 in TX wait and two out of 4,096 in pin wait. All logical memory traces match. The [SRAM audit](sram-power-audit.md) checks active clock edges, transactions and pin energy separately from the tile clock tree. These are activity-based estimates. They exclude delay-induced glitches, board components, pull-ups and the external PHY.

The [UART-to-SPI bridge](revision6-active-bridge.csv) transferred 256 bytes in 76,960 cycles with identical SRAM activity. Typical energy per byte fell from 3.857 nJ in merged Revision 5 and 4.009 nJ in initial Revision 6 to 3.747 nJ. Improvements over merged Revision 5 range from 2.62% to 2.86% across corners.

## Extracted timing

All three layouts use a 16.666 ns period, 50% duty, 250 ps uncertainty, 3.3332 ns I/O delays, 6 fF loads and 0.95/1.05 derates. The resolved constraints match the merged control apart from timestamps. The [period sweep](revision6-active-timing.csv) tests setup and hold directly, including the falling-edge paths. The next 0.01 MHz step fails in each case.

| Corner | Merged 5 setup / hold (ns) | Initial 6 setup / hold (ns) | Revised 6 setup / hold (ns) | Last passing MHz, merged 5 → initial 6 → revised 6 |
|---|---:|---:|---:|---:|
| Slow, 1.08 V, 125 °C | 0.288693 / 0.748067 | 0.592040 / 0.759941 | 0.768551 / 0.848821 | 62.15 → 64.59 → 66.09 |
| Typical, 1.20 V, 25 °C | 2.146086 / 0.400211 | 2.246301 / 0.429572 | 2.261321 / 0.446333 | 80.81 → 82.14 → 82.34 |
| Fast, 1.32 V, −40 °C | 3.013528 / 0.201974 | 3.050837 / 0.206901 | 3.065616 / 0.213854 | 93.99 → 94.65 → 94.92 |

All 18 enable and FIFO thresholds passed. The check covers 40 clock gates and 72 FIFO destinations per direction. The tightest margin above its threshold is typical RX0 → TX1 hold at 0.772161 ns against 0.769633 ns. Recheck it after any placement change.

| Path group | Slow setup / hold (ns) | Typical setup / hold (ns) | Fast setup / hold (ns) |
|---|---:|---:|---:|
| Gate enables | 2.584423 / 1.132887 | 7.929955 / 0.612827 | 10.479872 / 0.277683 |
| RX0 → TX1 | 12.365129 / 1.406400 | 13.865641 / 0.772161 | 14.747325 / 0.429074 |
| RX1 → TX0 | 12.290784 / 1.849777 | 13.816852 / 1.050397 | 14.701409 / 0.617536 |

**Use 50% duty.** The [duty sweep](revision6-active-duty.csv) passed 93/99 points, up from 90/99 on initial Revision 6 and 79/99 on merged Revision 5. Every previously passing point still passes. The sampled all-corner range is 46–55% with normal uncertainty and 47–53% with an additional ±125 ps per edge. At 50% the worst setup slack with extra jitter is +0.518551 ns. Six slow setup points fail at the edges of the sweep. The worst is −0.314749 ns at 45% with a shortened high phase.

**This report predates the output driver repair.** At the time of this
build the three global setup comparisons against `b98fc7d` failed. A
subsequent [clock-edge audit and reroute](revision6-setup.md) corrected
three full-cycle output shortfalls. The repaired route passes the
separate full-cycle and half-cycle checks.

## Physical checks and reproducibility

The build used LibreLane 3.1.0rc1, IHP SG13CMOS5L `e73adb4045731ddec21634146d536380057f6a26` and the local changes on `454c760`. It resumed the initial Revision 6 routed checkpoint after `Project.RouteClocks` (step 55). The two added steps, `Project.CompactCore` and `Project.RouteCore`, run before parasitic extraction and margin repair. As with the [first build](revision6.md#physical-build), the plan checks a specific synthesized tree. Placement or routing changes require remeasurement.

The routed design has zero detailed routing errors, antenna violations, unconnected pins, electrical violations, filtered unannotated nets, standard extraction overlaps and LVS errors. Both rails pass connectivity checks. Worst static VPWR drop and VGND rise in mV are 0.168 / 0.198 slow, 0.191 / 0.226 typical and 0.215 / 0.255 fast.

The GDS matches all 65,337 placements, 189,475 via instances and 59 original cell masters. GDS and OASIS match on all 28 layers by polygon XOR, instance transforms and label positions. OASIS writes 308 rotated labels upright. Both standard and direct-GDS Netgen comparisons matched uniquely with black-box SRAM interiors. Direct GDS extraction also produced 30 Magic overlaps and six terminal warnings. A control built from the PDK SRAM and two decap masters at the actual placements reproduced all 36 markers at identical coordinates and the SRAM `VSS!_uq0` diagnostic.

The packaged GDS SHA-256 is `4b4f3b62b266f24eb31c02c49373afbc5c79c5201d34e6b9e8f1f552c85c1042`. The packaged Verilog and nominal SPEF match the files used for post-route analysis.

## Verification

The packaged gate netlist passed 61/61 functional tests with the [same Icarus cell models](revision6.md#checks) used for the original comparison. Tiny Tapeout precheck passed all 10 checks, including zero KLayout markers across 332 categories. The independent precheck provides the full design-rule result. The LibreLane manufacturability summary lists DRC as N/A.

The RTL run passed 71/71 tests, 264 FIFO cases, 6/6 bridge tests and 5/5 SNI points. The compiler, tooling and Rust suites passed 252, 293 and 22 tests respectively. Lint, the golden images, SRAM layout check and Yosys packet-gating proof passed. All 12 delay-annotated SNI runs passed, including the two 45% and 55% duty stress settings with extra jitter. The packet traces exercise a subset of paths. Use static timing for the operating limits.

Follow the [physical build and test commands](revision6.md#commands) with the revised sources. For a fresh comparison, set `CONTROL` to the merged Revision 5 route and `RUN` to the revised route. The paired replay generates the Clock group fields used by the last command.

```sh
make power-audit CONTROL=runs/merged5 RUN=runs/wokwi JOBS=4
python scripts/wake_report.py test/output/sram-audit/full
python scripts/active_power.py test/output/sram-audit/full
```

The [comparison script](../scripts/active_power.py) verifies all 60 keys, measurement lengths, memory counts and merged control estimates. It checks the mean active improvement independently at each corner and rejects a loss on any of the 18 idle measurements. Compare `clocks.csv` with [the original edge counts](revision6-clocks.csv) to verify wake behavior.
