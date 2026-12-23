# Revision 5 clock tree at 60 MHz

**The optimized layout meets 60 MHz at all three configured IHP corners.** Mean estimated core power is 0.785198 mW, 11.95% below the split-SRAM Revision 4 baseline and 16.48% below the original Revision 5 layout. It uses less power than Revision 4 in 51 of 51 matched comparisons.

The cost is less setup headroom. The slow-corner margin fell from 1.590 ns on the original Revision 5 to 0.890 ns. Worst hold improved from 55.7 to 74.3 ps. Total placed area excluding filler grew 0.24%. The same four SRAMs fit in the existing 8 × 4 tile footprint.

## What changed

Both input synchronizer stages still sample on every external clock edge. A new IHP integrated gate below the core gate clocks 17 registers together. They store pin history, the host response, channel selection and both route enables. On a core clock edge the gate opens for reset, a synchronized request or a change in the synchronized pin vector. When an edge is skipped, the history already holds the required sample. FIFO transfers and channel execution retain their own clocks.

```text
clk
├── 32 host and pin synchronizer flops
└── core_gate   reset, host request or either lane running
    ├── interface_gate   reset, host request or changed pins
    │   └── 8 pin history + 7 host + 2 route bits
    ├── lane 0 clock gates and SRAMs
    └── lane 1 clock gates and SRAMs
```

Before hold repair, the flow removes six single-load delay stages from the always-on path, four more than before. The post-route trim now bypasses three stages, one on the synchronizer branch and one per packet parent. The interface gate now drives every register that previously took the core clock directly. The final layout has 31 always-on buffers and 48 shared core buffers, down from 40 and 88. The new interface branch has seven.

An initial trial exposed an unknown packet-state bit on a cold start in functional gate simulation. Moving the synchronous reset and cancel selection to the state register and preserving its decode signal made the idle state explicit. The first test now checks all ten state bits before any SRAM read. The figures here use the corrected build.

## Estimated core power

| Corner | R4 (mW) | Original R5 (mW) | Optimized R5 (mW) | vs R4 | vs original R5 | Lower than R4 |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 0.670454 | 0.708212 | 0.586579 | -12.51% | -17.17% | 17/17 |
| Typical | 0.845899 | 0.893038 | 0.741127 | -12.39% | -17.01% | 17/17 |
| Fast | 1.158924 | 1.219075 | 1.027887 | -11.31% | -15.68% | 17/17 |
| All | 0.891759 | 0.940108 | 0.785198 | -11.95% | -16.48% | 51/51 |

The OpenSTA clock group averaged 0.426345 mW on Revision 4, 0.466059 mW on original Revision 5 and 0.365414 mW after optimization. Clock group power fell 21.59% and accounts for 65.0% of the reduction from the original Revision 5. The totals include the effects of the new placement, hold repair and reset logic.

All 17 shared workloads use the same windows and programs with internal routing disabled. The comparison checks all eight top-level signals and the sequence of logical SRAM transactions. Measured core-gate edges match the original Revision 5. The activity analysis uses functional gate VCDs, propagated SRAM read activity and sampled SRAM access energy. Each workload and corner is equally weighted. Percentage changes are ratios of means.

These estimates exclude host loading, FIFO prefill, delay-induced glitches, pads, transceivers and board losses. A specific application will have a different workload mix. Silicon measurements may differ.

[Full results for all 51 pairs, including the clock group and stock OpenSTA values](revision5-clock-power.csv)

### Active UART-to-SPI bridge

This separate measurement sends 256 ordered bytes at 2 Mbaud to a 5 MHz SPI transmitter. The interface registers received 1,408 of the 76,960 core pulses, skipping 98.17%. The check covers data order, clock spacing, chip select, MOSI stability and empty FIFOs after the transfer. Revision 4 lacks this internal route.

| Corner | Original R5 (mW) | Optimized R5 (mW) | Change | Optimized nJ/byte |
|---|---:|---:|---:|---:|
| Slow | 0.731493 | 0.604533 | -17.36% | 3.029 |
| Typical | 0.918950 | 0.760215 | -17.27% | 3.809 |
| Fast | 1.254408 | 1.054629 | -15.93% | 5.284 |

## Timing and layout

IHP SG13CMOS5L, 16.666 ns period, 250 ps clock uncertainty, 20% I/O delays and 0.95/1.05 early and late derates. All three PVT combinations use nominal extracted interconnect. The fast logic view uses −40 °C and the paired SRAM view uses −55 °C. No other RC corners were analyzed. The frequency column is the tool’s register-to-register estimate.

| PVT | R4 setup (ns) | R5 setup (ns) | Optimized setup (ns) | Optimized hold (ps) | Optimized Fmax (MHz) |
|---|---:|---:|---:|---:|---:|
| Slow, 1.08 V, 125 °C | 1.9353 | 1.5901 | 0.8900 | 536.80 | 63.39 |
| Typical, 1.20 V, 25 °C | 6.4797 | 6.5199 | 6.5097 | 251.56 | 102.39 |
| Fast, 1.32 V | 8.7561 | 8.7691 | 8.7392 | 74.25 | 157.81 |

Setup and hold total negative slack are zero. Setup is limited by the lane 1 low SRAM bank to watchdog counter bit 5. The tightest hold path runs from host synchronizer bit 2 to lane 0 TX FIFO storage. Direct RX-head to peer TX data paths meet timing at all 72 destinations per lane. Their least margins are 13.067 ns for setup and 288.36 ps for hold.

| Metric | R4 | Original R5 | Optimized R5 |
|---|---:|---:|---:|
| Clock buffers | 850 | 877 | 823 |
| Balancing stages | 98 | 124 | 77 |
| Integrated clock gates | 39 | 39 | 40 |
| Sequential cells | 1,935 | 1,937 | 1,937 |
| Standard cells (µm²) | 301,325 | 303,092 | 304,317 |
| Total including SRAM, excluding fill (µm²) | 499,279 | 501,046 | 502,271 |
| Core utilization (%) | 41.3251 | 41.4714 | 41.5728 |

## Verification and reproduction

- The optimized source is `c55eac1`. The original Revision 5 is `75b3c7f`. The preserved Revision 4 layout corresponds to `e539928`. Its original run metadata names `e9fb7e1`, and the archived synthesis was matched byte for byte to the split-SRAM snapshot.
- `make verify` passed 123 tool tests, 264 FIFO cases, 59 RTL tests, 40 packet clock assertions and 53 routed functional gate tests. A separate synthesis run passed the same 53 tests. `make test-bridge` delivered 256 bytes at each of 0.25, 0.5, 1 and 2 Mbaud.
- All 40 gates passed enable setup and hold at every corner. The 421 timed endpoints affected by hold pruning have at least 140.814 ps against the 110 ps guard. `make hold-report` checked individual hold repairs.
- Layout checks passed both supply rails, LVS, routing, antenna, overlap, parasitic coverage and electrical limits. All ten Tiny Tapeout prechecks passed, including full KLayout DRC. GDS and OASIS agreed across 28 layers at zero coordinate tolerance after normalizing duplicate shapes and text orientation.
- LibreLane reports 40 missing power-pin warnings at RTL, two more for the new IHP gate. Its powered netlist connects VDD to VPWR and VSS to VGND. The 424 initial power-grid warnings precede stripe extension. Final rail connectivity and LVS passed.
- The project runs GDS DRC through Tiny Tapeout. Standalone LibreLane Magic and KLayout DRC are disabled. Gate simulation is functional, with timing checked separately by extracted STA.
- Repeat the paired audit with `make power-audit CONTROL=/path/to/r4/run` in the WSL project environment. Both routed runs and their referenced libraries must be accessible to the project tool wrapper. `make power` independently reproduced the 51 raw candidate power rows.
