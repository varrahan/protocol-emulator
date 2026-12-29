# Merged main at 60 MHz

**The 6 × 4 layout meets the 60 MHz constraints at 50% duty in all three nominal-RC corners. The stricter project margin checks remain open.** The Ethernet transmit registers make the high and low phases of the clock part of the timing budget. Keep a 50% clock at 60 MHz. At the slow corner, some points in the 45–55% duty window fail setup.

The layout uses the RTL of merge `454c760` with explicit supply connections and physical repairs on `signoff/merged-454c760`. The packaged build is `e16d63a`. It retains the two FIFO routes, four SRAM banks, falling-edge SNI transmit registers and the existing instruction set. Behavior trees are compiled in software. The comparison uses [revision 5](revision5-margin.md) at hardware commit `0084936`, also the source at `bb04880`. Concurrent revision 6 work is outside this comparison.

## Timing and margin

The [timing measurements](main-timing.csv) use LibreLane 3.1.0rc1, IHP SG13CMOS5L PDK `e73adb4045731ddec21634146d536380057f6a26`, a 16.666 ns clock, 250 ps uncertainty, 3.3332 ns I/O delays, a 6 fF output load and 0.95/1.05 timing derates. The fast SRAM library is characterized at −55 °C. Each result below uses the design’s own extracted wiring. Both setup and hold total negative slack are zero in all three views at the design clock.

| Corner | Setup slack, rev 5 → main (ns) | Hold slack, rev 5 → main (ps) | Last passing sweep point, rev 5 → main (MHz) |
|---|---:|---:|---:|
| Slow, 1.08 V, 125 °C | 2.060597 → 0.288693 | 716.645 → 748.067 | 68.46 → 62.15 |
| Typical, 1.20 V, 25 °C | 6.908309 → 2.146086 | 380.060 → 400.211 | 102.48 → 80.81 |
| Fast, 1.32 V, −40 °C | 9.014504 → 3.013528 | 200.146 → 201.974 | 130.69 → 93.99 |

At 50% duty, shortening the period while keeping interface delays and uncertainty fixed puts the slow setup boundary between 62.15 and 62.16 MHz, down about 9.2% from rev 5. Every next 0.01 MHz step in the table failed setup. These are model results. OpenSTA’s single clock summary reports 68.468 → 67.322 MHz at slow, 110.319 → 108.568 MHz at typical and 169.668 → 168.146 MHz at fast. Using that statistic as a system limit would overstate available margin. The direct sweep rechecks the half-cycle and I/O paths.

The limiting slow path launches on a rising edge and captures in `lane1.stream.sni_data` at the falling edge. The worst SNI register-to-port path, to `uio_out[1]`, has 0.632025 ns remaining in the other half-cycle. Their sensitivities have opposite signs. Fast hold improved by 1.828 ps and clears the 200 ps target with very little margin.

### What still fails

- `scripts/check_layout.py` passes the physical checks and 60 MHz timing. Its separate historical setup floors of 1.977273, 6.808206 and 8.937719 ns exceed the measured slow, typical and fast values.
- `scripts/check_clocks.py` checks 40 clock enables and 72 FIFO destinations in each direction. Eleven group minima fall below the older build’s thresholds. Both FIFO hold groups and RX1 → TX0 setup regress at all three corners. Enable setup falls below the baseline at slow and typical. All slacks are positive. Slow enable setup is 1.812040 ns. The tightest FIFO hold is 267.542 ps.
- The [clock sweep](main-duty.csv) covers 45–55% high time in one-point steps. Of 99 checks, 79 pass. All 20 failures are slow-corner setup. At the sampled points, 49–53% passes with the specified uncertainty. Adding ±125 ps edge jitter reduces this range to 50–52%. At 50%, the worst extra-jitter setup slack is +38.693 ps. At 45% it is −794.607 ps. Typical and fast pass all sampled points.

| Path group | Slow, rev 5 → main | Typical, rev 5 → main | Fast, rev 5 → main |
|---|---:|---:|---:|
| Enable setup (ns) | 2.060597 → 1.812040 | 7.601368 → 7.455216 | 10.462857 → 10.718802 |
| RX0 → TX1 setup (ns) | 11.481045 → 12.430482 | 13.316534 → 13.925186 | 14.370645 → 14.750120 |
| RX1 → TX0 setup (ns) | 12.254356 → 11.766885 | 13.797425 → 13.476560 | 14.672335 → 14.447521 |
| Enable hold (ps) | 1,117.012 → 1,203.766 | 524.760 → 644.124 | 220.887 → 341.936 |
| RX0 → TX1 hold (ps) | 1,491.088 → 1,202.162 | 827.673 → 651.740 | 443.967 → 327.632 |
| RX1 → TX0 hold (ps) | 1,819.352 → 1,033.000 | 1,040.536 → 536.574 | 631.483 → 267.542 |

Both margin scripts intentionally return nonzero. The historical setup and group floors use the earlier revision 5 build `b98fc7d`. The separate 200 ps fast hold requirement passes. The comparisons above use the later `0084936` build. A production release requiring rev 5 margins or a wide duty specification needs further timing work. Favor shortening the data paths into the falling-edge registers and from those registers to the pads. Moving the falling-edge clock alone trades setup margin between the two halves.

## Area

| Metric | Rev 5 | Merged main | Change |
|---|---:|---:|---:|
| Tile | 6 × 4 | 6 × 4 | Same |
| Standard cells (µm²) | 309,567 | 311,621 | +2,054 |
| Four SRAMs (µm²) | 197,954 | 197,954 | 0 |
| Placed area excluding fill (µm²) | 507,521 | 509,575 | +0.405% |
| Core utilization | 56.2402% | 56.4678% | +0.2276 points |
| Flip-flops | 1,937 | 1,941 | +4 |
| Clock buffers including dummy loads | 819 | 879 | +60 |
| Clock gates | 40 | 40 | 0 |

Both outlines measure 1,289.28 × 710.64 µm. Area uses the reported standard-cell and macro subtotals. The filled instance area includes filler and decoupling cells.

## Power at 60 MHz

**Mean power rose by 63.210 µW (+8.71%).** The clock network’s estimated power rose from 300.543 to 358.363 µW and accounts for about 91% of that increase. The SRAM contribution moved from 43.256 to 43.287 µW. Total power increased in all 51 comparisons, by 4.66% to 16.91%.

| Cases | Total, rev 5 → main (µW) | Change | Dynamic, rev 5 → main (µW) |
|---|---:|---:|---:|
| All | 725.919 → 789.129 | +8.71% | 680.206 → 743.594 |
| Slow | 561.349 → 611.413 | +8.92% | 534.639 → 584.563 |
| Typical | 694.165 → 757.132 | +9.07% | 669.335 → 732.427 |
| Fast | 922.244 → 998.841 | +8.31% | 836.644 → 913.791 |
| Ethernet TX and RX | 1,120.268 → 1,214.567 | +8.42% | 1,074.558 → 1,169.037 |
| USB TX and RX | 780.328 → 871.651 | +11.70% | 734.628 → 826.130 |
| Stopped | 187.815 → 201.045 | +7.04% | 142.172 → 155.575 |

Mean dynamic power rose 9.32%. Mean leakage fell from 45.713 to 45.535 µW. The uncorrected OpenSTA mean rose from 721.945 to 785.174 µW (+8.76%).

[All 51 workload and corner pairs](main-power.csv) carry equal weight. Each design ran the same 17 input sequences on its own gate netlist with its own parasitics. The audit compared window lengths and SRAM transactions, checked activity propagation and used the same clock-edge and pin-activity SRAM correction as rev 5. The rev 5 replay agreed with the published values to rounding. These are activity-based estimates for the tile. Board and PHY consumption are outside the measurement.

The [separate UART-to-SPI bridge replay](main-bridge.csv) moved 256 bytes in 76,960 cycles on both designs. The SRAM transaction logs matched byte for byte. Typical power increased from 709.546 to 769.760 µW (+8.49%) and energy per byte rose from 3.555 to 3.857 nJ.

## Repairs and physical checks

1. The original powered lint reported 42 missing-pin warnings across 21 RTL sites, one per VDD and VSS connection. The alternate FIFO generate branch is wired too. The power-aware build connects VDD to VPWR and VSS to VGND in the top, protocol channels and packet engines. The powered lint reports zero errors and zero warnings without suppressions. The final audit checks 65,267 standard cells and four SRAMs, including each array supply. All 130,546 supply pins match their intended rails.
2. The original grid check flagged 276 VPWR and 148 VGND locations before stripe extension. These were separate from the lint warnings. Both nets pass connectivity after extension and after routing and fill. Worst static VPWR drop and VGND rise in mV were 0.189 / 0.188 at slow, 0.213 / 0.213 at typical and 0.241 / 0.241 at fast. These PDNSim estimates use the flow’s supply-source model and exclude package transients.
3. The physical flow sizes 113 setup drivers and 98 SNI path cells, trims delay chains and inserts 502 local buffers after extraction. It checks all 924 protected clock routes. A timed Ethernet replay exposed a second TXD enable pulse during ownership handoff. Each lane now uses one selector for that decision. The audit checks 528 input combinations and the connections outside the two cones. A private buffer on lane 0 state bit 2 recovers the fast hold target after remapping.
4. Routing DRC, antenna, disconnected pin, slew, capacitance, fanout, unannotated net and LVS error counts are zero. Tiny Tapeout precheck passed all ten checks. The independent KLayout SG13CMOS5L deck reported zero markers across 332 categories. This is the full DRC result. The LibreLane summary lists DRC as N/A because the PDK deck runs separately.
5. Netgen matched the powered netlist uniquely for both DEF/LEF and direct GDS extraction. SRAM interiors are black boxes in LVS. A control with one unmodified PDK SRAM and two decap masters, without project wiring, reproduced all 30 Magic SRAM overlap markers and six decap terminal warnings at the same coordinates. It also reproduced the SRAM subscript, word-line and `VSS!_uq0` diagnostics. Standard extraction reported zero illegal overlaps. The control localizes those messages to the library extraction.
6. The final GDS (SHA-256 `42170dd6ae12e066903359a4aece4b304785d0f5280ee9b138eafab477fb92d0`) matches all 65,271 DEF placements, 185,352 vias and 59 PDK masters. The GDS and OASIS layouts have zero polygon XOR on 28 layers. Instance transforms and label locations also agree.

## Verification and reproduction

The RTL suite passed 68 tests plus six bridge tests. Post-synthesis and routed netlists each passed 59 gate-level tests. All 12 timed Ethernet runs passed 15 packet cases each, including corrupt and unrelated frames. They used OpenSTA SDF-derived Icarus delays at slow, typical and fast, with independent pad offsets up to ±2 ns, and clock duty / peak jitter combinations of 50% / 0 ps, 50% / 125 ps, 45% / 125 ps and 55% / 125 ps. Finite packet traces exercise selected paths. Static timing covers the remaining constrained paths and sets the clock limits above.

For a clean checkout with the pinned tools and PDK, run `make check`, `make test-bridge`, `make test-packet-gates` and `make harden`. The last target stops at the retained historical margin test after finishing LibreLane. Run `python scripts/check_clocks.py` separately to see the group comparisons. For this build, packaging, precheck and simulation ran independently so their results remain available despite those exits. The final route reuses the matching synthesis through margin-routing checkpoints from the full hardening run. The RTL hashes, route, powered netlist and SPEF were checked against the inputs used for verification.

```sh
source .venv/bin/activate
python tt/tt_tool.py --pdk ihp-sg13cmos5l --print-stats --create-tt-submission
make precheck
make test-gl
python scripts/sni_core_sta.py --route runs/wokwi --duties $(seq 45 55)
python scripts/sni_core_sta.py --route runs/wokwi --duties $(seq 45 55) --extra-jitter-ps 125
```

The timing sweeps return nonzero for any failing point. Use the per-point results to identify the supported conditions. The post-route cell names, free sites and protected paths in the physical plan are specific to this synthesis and placement. Recheck them if the netlist changes.
