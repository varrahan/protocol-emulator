# Revision 5 fast-corner hold at 60 MHz

**Worst hold slack improved from 75.82 ps to 126.03 ps** (+50.21 ps, +66.2%). Slow-corner setup changed from 1.7349 ns to 1.8467 ns. Estimated mean core power fell by 0.71%. Placed area including SRAM rose by 593 µm² (0.118%).

The baseline is the Revision 5 setup optimization at `092b92e`, hardened at `b8b2bbf`. The new build is `d667551`. The two runs used the same RTL, floorplan, PDK, workload windows and timing constraints. Synthesis and the first routed netlist and DEF matched byte for byte. The first extracted parasitics also matched after excluding the timestamp.

## Hold repairs

After testing possible hold removals, the flow restores every delay that survived selection and projects the clock and SRAM driver changes again. This avoids adding new delays on the basis of removals the router will never make.

- An input below 75 ps in either the original or trimmed clock model receives a long IHP delay cell. The projected slow setup requirement is 2.65 ns. This selected 13 inputs.
- An additional 40 inputs below 125 ps in the final clock preview receive the smaller IHP delay cell. These require 2.25 ns of projected setup. All insertions use unshared data nets.
- The trim removes six additional single-load stages. One is on the synchronizer branch, four are distributed across the long core branches, and one advances the SRAM and timing branch. The integrated gates and their SRAM leaves stay connected. The final extraction includes the new clock topology.
- To preserve typical and fast setup at the output enables, the flow doubles the drive of the most heavily loaded internal ×1 fanout buffer on the worst typical path if it drives at least 60 fF. It selected `fanout826` on the path to `uio_oe[6]`. The 12 SRAM path substitutions are unchanged.

The first routed trial (`718a645`) raised fast hold to 126.05 ps and slow setup to 1.8423 ns. Its worst typical and fast setup margins fell by 11.4 ps and 7.4 ps. Both paths ended at `uio_oe[6]`. The final build adds the output buffer resize above. Both full runs selected the same 361 removals and the same 53 delay types and pins.

The final DEF and netlist matched the planned delay type and destination for all 53 additions. Those inputs have at least 157.33 ps of fast hold and 2.331 ns of slow setup. Of the 1,000 worst fast paths reported, 21 were below 110 ps before the change and 0 afterward. The independent pin audit covered 1,937 register data inputs and 296 SRAM inputs per corner.

## Extracted timing

| Corner | Hold before (ps) | Hold now (ps) | Setup before (ns) | Setup now (ns) | Fmax before (MHz) | Fmax now (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 529.74 | 596.48 | 1.7349 | 1.8467 | 66.97 | 67.48 |
| Typical | 246.65 | 307.44 | 6.5113 | 6.6421 | 108.41 | 109.06 |
| Fast | 75.82 | 126.03 | 8.7401 | 8.8220 | 166.27 | 167.61 |

Repeating static timing analysis of both layouts with the original constraints reproduced the setup and hold results. The earlier limiting path from `host_sync[2]` to `lane0.txq.data[1][6]` now has 310.45 ps of fast hold. The new limiting hold path runs from `lane0.stream.phase[4]` to `lane0.stream.phase[3]`. The previous slow setup path from lane 1 high SRAM bit 21 to `lane1.stream.tx[0]` now has 1.8468 ns of slack.

Setup and hold total negative slack are zero in all three views. Individual paths can shift in either direction. Across the 40 clock enables, the least setup margin changed from 1.8643 to 1.8606 ns. Their least hold margin changed from 284.32 to 289.81 ps. Both FIFO routes meet timing at all 72 data destinations per direction. Their lowest margins are 13.094 ns of setup and 296.31 ps of hold.

The period is 16.666 ns with 250 ps uncertainty, 20% I/O delays, and early and late derates of 0.95 and 1.05. The IHP SG13CMOS5L views use 1.08 V at 125 °C, 1.20 V at 25 °C and 1.32 V at −40 °C for logic and −55 °C for SRAM. All three use nominal extracted interconnect. Fmax is the register-to-register STA estimate. Additional RC corners were outside the configured flow.

## Area

| Metric | Previous R5 | New R5 | Change |
|---|---:|---:|---:|
| Standard cells (µm²) | 304,346 | 304,939 | +593 |
| SRAM (µm²) | 197,954 | 197,954 | 0 |
| Total excluding fill (µm²) | 502,300 | 502,893 | +593 |
| Clock buffers | 818 | 812 | -6 |
| Clock balancing stages | 72 | 66 | -6 |
| Integrated clock gates | 40 | 40 | 0 |
| Sequential cells | 1,937 | 1,937 | 0 |

Core utilization changed from 41.5752% to 41.6243%. The four SRAMs remain in the same 8 × 4 tile footprint.

## Estimated core power

| Corner | Previous R5 (mW) | New R5 (mW) | Change | Lower power |
|---|---:|---:|---:|---:|
| Slow | 0.583236 | 0.578974 | -0.73% | 17/17 |
| Typical | 0.736908 | 0.731469 | -0.74% | 17/17 |
| Fast | 1.022657 | 1.015827 | -0.67% | 17/17 |
| Mean | 0.780934 | 0.775423 | -0.71% | 51/51 |

OpenSTA clock power changed from 0.361148 to 0.355619 mW (-1.53%). The clock tree saved 5.528 µW on average, while combinational power rose by 0.018 µW. The raw OpenSTA totals were lower in 51 of 51 pairs. The new estimate is 13.05% below the earlier matched Revision 4 mean of 0.891759 mW. The [full comparison](revision5-hold-power.csv) includes raw and adjusted totals and group contributions.

Each mean equally weights 17 shared workloads with internal routing disabled, with equal corner weights for the aggregate. Percentage changes compare means. All eight top-level signal traces, SRAM transaction sequences, and core and interface clock edges matched. The independent baseline replay reproduced the archived totals. The analysis uses gate-level functional VCDs, extracted capacitance, propagated SRAM output activity and sampled access energy. Estimates exclude host loading, FIFO prefill, delay-dependent glitches, pads and board losses. Silicon measurements and other workload mixes may differ.

### UART-to-SPI bridge with routing enabled

A separate test sent 256 ordered bytes at 2 Mbaud through the internal FIFO route to a 5 MHz SPI transmitter. Both versions finished with empty FIFOs. Their eight top-level signal traces matched over all 76,960 cycles.

| Corner | Previous R5 (mW) | New R5 (mW) | Change | New nJ/byte |
|---|---:|---:|---:|---:|
| Slow | 0.600980 | 0.596533 | -0.74% | 2.989 |
| Typical | 0.755734 | 0.750060 | -0.75% | 3.758 |
| Fast | 1.049074 | 1.041956 | -0.68% | 5.220 |

## Verification

- `make verify` passed 127 tool tests, 264 FIFO cases, 59 RTL tests, 40 formal assertions and 53 routed gate-level tests. A separate synthesis simulation passed all 53 tests. `make test-bridge` passed five tests including 256-byte transfers at 0.25, 0.5, 1 and 2 Mbaud.
- The 416 timed destinations downstream of a pruned delay have at least 142.836 ps against the local 110 ps guard. `make hold-report` checked the individual repairs. All final STA uses the routed netlist and extracted parasitics without preview overrides.
- Both supply rails, LVS, routing, antenna, overlap, electrical and parasitic coverage checks passed. All ten Tiny Tapeout prechecks passed, including KLayout DRC. GDS and OASIS matched across 28 layers after normalizing duplicate shapes and text orientation.
- The existing 40 lint warnings concern RTL power pins. The 424 initial grid warnings precede stripe extension. All 40 gates have both supplies connected in the powered netlist. The standalone LibreLane Magic and KLayout DRC steps remain disabled. LibreLane has no threshold for flagging wire-length outliers, and its IR-drop model lacks voltage source locations.
- For reproduction, run `make power` and `make power-audit CONTROL=/path/to/previous/routed/run` under WSL with both runs and PDKs accessible to the project tool wrapper.
