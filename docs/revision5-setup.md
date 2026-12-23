# Revision 5 slow-corner setup at 60 MHz

**Worst setup slack improved from 0.890 ns to 1.735 ns** (+0.845 ns, +94.9%). All three configured corners pass setup, hold and clock-enable timing. Mean estimated core power changed from 0.785198 mW to 0.780934 mW (-0.54%). Total placed area including SRAM changed by +29 µm² (+0.0058%).

The comparison starts from the clock-optimized Revision 5 design `c55eac1`, documented in `b44dd9f`. The new physical build uses `b8b2bbf`. The audit fix in `0407757` recognizes escaped clock instance names. It changes the checker and its test only. Both layouts used the same RTL, PDK, floorplan, pin constraints, clock period and timing derates. Synthesis and the first detailed route matched byte for byte. The first parasitic extraction matched after removing its timestamp. Revision 4 remains the reference for the earlier power savings.

## What changed

The original worst path started at lane 1 low SRAM bit 1 and ended at watchdog counter bit 5. This SRAM bit was the source for 42 of the 44 reported paths with less than 1.8 ns of setup slack. The physical flow now makes two changes after the first detailed route.

1. OpenSTA reports the slowest SRAM path and four SRAM-to-clock-enable paths. Below 1.8 ns slack the flow selects ×1 buffers and inverters driving at least 70 fF for ×4 drive. Below 1.2 ns it also selects loads from 40 fF up to but excluding 70 fF for ×2. Five drivers went to ×4 and seven to ×2. The placement step reroutes the nets connected to these drivers and keeps unrelated cells fixed.
2. The clock trim removes one extra serial balancing stage on the synchronizer path and one in each of four long core branches. This reduces recurring clock power and advances capture along with launch. No gate tap or memory leaf was removed. The same changes enter the hold preview. All signoff results use the final routed netlist and extraction without preview overrides.

## Timing

| Corner | Setup before (ns) | Setup after (ns) | Hold before (ps) | Hold after (ps) | Fmax before (MHz) | Fmax after (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 0.8900 | 1.7349 | 536.80 | 529.74 | 63.39 | 66.97 |
| Typical | 6.5097 | 6.5113 | 251.56 | 246.65 | 102.39 | 108.41 |
| Fast | 8.7392 | 8.7401 | 74.25 | 75.82 | 157.81 | 166.27 |

Repeating static timing analysis on both extracted netlists with the original SDC reproduced the final timing results. The original SRAM-to-watchdog path went from 0.8900 ns to 2.6757 ns. The limiting path now starts at lane 1 high SRAM bit 21 and ends at `lane1.stream.tx[0]`. Among the 1,000 reported slow paths, the number below 1.8 ns fell from 44 to 7. The least gate-enable margins across the new layout are 1.8643 ns setup and 284.32 ps hold. Setup and hold TNS are zero. Both FIFO directions pass at all 72 data destinations per direction and corner. Their lowest margins are 13.079 ns setup and 292.97 ps hold.

The clock period is 16.666 ns, uncertainty 250 ps, I/O delays 20%, and early and late derates 0.95 and 1.05. IHP SG13CMOS5L slow uses 1.08 V at 125 °C, typical uses 1.20 V at 25 °C and fast uses 1.32 V at −40 °C for logic and −55 °C for SRAM. All views use nominal extracted interconnect. Fmax is the register-to-register STA estimate. Additional RC corners were outside the configured flow.

## Area

| Metric | Clock-optimized R5 | New R5 | Change |
|---|---:|---:|---:|
| Standard cells (µm²) | 304,317 | 304,346 | +29 |
| SRAM (µm²) | 197,954 | 197,954 | +0 |
| Total excluding fill (µm²) | 502,271 | 502,300 | +29 |
| Clock buffers | 823 | 818 | -5 |
| Balancing stages | 77 | 72 | -5 |
| Integrated clock gates | 40 | 40 | +0 |
| Sequential cells | 1,937 | 1,937 | +0 |

The footprint remains 8 × 4 tiles with four SRAM banks. Utilization changed from 41.5728% to 41.5752%.

## Estimated core power

| Corner | R4 (mW) | Clock-optimized R5 (mW) | New R5 (mW) | vs prior R5 | vs R4 | Lower than prior R5 |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 0.670454 | 0.586579 | 0.583236 | -0.57% | -13.01% | 17/17 |
| Typical | 0.845899 | 0.741127 | 0.736908 | -0.57% | -12.88% | 17/17 |
| Fast | 1.158924 | 1.027887 | 1.022657 | -0.51% | -11.76% | 17/17 |
| Mean | 0.891759 | 0.785198 | 0.780934 | -0.54% | -12.43% | 51/51 |

OpenSTA clock group power changed from 0.365414 mW to 0.361148 mW (-1.17%). 51 of 51 paired estimates are below Revision 4. The savings for individual workload and corner pairs range from 0.30% to 1.30% versus the prior Revision 5. The [full power table](revision5-setup-power.csv) includes the individual workload deltas, clock group, dynamic and leakage components, and raw OpenSTA estimates.

Both R5 layouts ran all 17 shared programs with the same stimulus and activity windows. All eight top-level traces, SRAM transaction sequences, core and interface clock edges matched. The archived baseline power and bridge data were independently reproduced. The mean equally weights every program and corner, and percentage changes compare means. The Revision 4 values come from the earlier matched comparison.

These are post-layout estimates from functional VCDs and extracted capacitance, including propagated SRAM output activity and sampled memory access energy. They exclude host loading, FIFO prefill, delay-dependent glitches, pads and board losses. Actual silicon power depends on operating conditions and workload mix.

### Active UART-to-SPI bridge

The separate transfer runs at 2 Mbaud UART and 5 MHz SPI with internal routing enabled. Both versions delivered 256 bytes in order over 76,960 cycles and finished with empty FIFOs. All eight top-level traces matched for the entire transfer. The interface gate passed the same 1,408 pulses in both runs.

| Corner | Prior R5 (mW) | New R5 (mW) | Change | New nJ/byte |
|---|---:|---:|---:|---:|
| Slow | 0.604533 | 0.600980 | -0.59% | 3.011 |
| Typical | 0.760215 | 0.755734 | -0.59% | 3.786 |
| Fast | 1.054629 | 1.049074 | -0.53% | 5.256 |

## Checks and reproduction

- `make verify` passed 125 tool tests, 264 FIFO cases, 59 RTL tests, 40 formal assertions and 53 routed functional gate tests. A separate synthesis simulation passed 53 tests. `make test-bridge` passed all five checks at UART rates of 0.25, 0.5, 1 and 2 Mbaud.
- All 40 clock gates passed setup and hold at every corner. The 416 timed destinations affected by hold pruning kept at least 144.936 ps against the 110 ps local guard. The guard applies only to those destinations. `make hold-report` checked individual timing repairs.
- Both supply rails, LVS, routing, antenna, overlap, electrical and parasitic coverage checks passed. All ten Tiny Tapeout prechecks passed, including KLayout DRC. GDS and OASIS agreed across 28 layers after normalizing duplicate shapes and text orientation. The standalone LibreLane Magic and KLayout DRC steps remain disabled as in the reference flow. The 424 power-grid warnings precede stripe extension. Final connectivity and LVS passed.
- The shared RTL lint run still reports 40 missing power pins. All 40 clock gates have VDD and VSS connected to the expected rails in both powered netlists. LibreLane does not check wire-length outliers without a threshold, and its IR-drop estimate lacks source-location data.
- Use `make power` for the raw workload totals. To reproduce the paired audit use `make power-audit CONTROL=/path/to/clock-optimized/run` with both layout trees and their PDK paths visible to the project tool wrapper.
