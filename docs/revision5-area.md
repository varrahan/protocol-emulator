# Revision 5 area reduction at 60 MHz

**Placed area fell by 7,855 µm² (1.56% including SRAM, 2.58% of standard cells).** All three process corners gained setup and hold margin. Estimated mean core power changed by -0.32%. The 8 × 4 Tiny Tapeout footprint and four memory macros are unchanged. The saving frees placement space inside the existing tile allocation.

The baseline is Revision 5 at `c0379c9`, hardened at `d667551`. The area build is `dadf8d2`. RTL, synthesis, clock constraints, floorplan, PDK and activity windows were held constant. The two synthesized netlists, first routed netlists and first routed DEF files matched byte for byte. The first extractions matched after removing the timestamp.

## Where the area went

| Metric | Previous R5 | Area build | Change |
|---|---:|---:|---:|
| Standard cells (µm²) | 304,939 | 297,084 | -7,855 |
| SRAM (µm²) | 197,954 | 197,954 | 0 |
| Total excluding fill (µm²) | 502,893 | 495,038 | -7,855 |
| Clock buffers | 812 | 812 | 0 |
| Integrated clock gates | 40 | 40 | 0 |
| Flip-flops | 1,937 | 1,937 | 0 |
| Tie-high cells | 1,945 | 802 | -1,143 |

Utilization fell from 41.6243% to 40.9741%. Counting changed instances in the final DEF files and multiplying by LEF cell sizes gives -8,295.44 µm² in high ties, +419.13 µm² in delay cells and +21.77 µm² in other cells. The sum agrees with the reported integer areas to within 1 µm².

Each flip-flop originally had a private cell holding its unused asynchronous reset high. After placement the flow groups nearby inputs under an existing driver. Every group includes the original load. A driver serves at most four registers, each within 18 µm Manhattan distance measured between placement origins. The flow leaves live resets, ports, SRAM pins and low ties alone.

The new connections form 188 pairs, 122 groups of three and 237 groups of four. The other 247 registers retain private ties. The checker rebuilds the plan from the original DEF, matches the source and polarity of every reset and checks all high-tie names and output nets in the final netlist. This removed 1,143 cells without changing any register or clock gate.

## Leakage and physical fill

A separate build at `3f1d510` left the standard filler pass to use the entire reclaimed space. Many gaps then acquired extra decoupling cells, increasing leakage during standby. In the final build, after signal routing, each released four-site gap first receives one centered two-site passive spacer. The standard filler pass handles the remaining space. The two builds have identical signal layouts before fill, and identical extracted setup and hold results. Both estimates below include physical fill.

| Physical fill | Previous R5 | Standard fill trial | Final |
|---|---:|---:|---:|
| `decap_8` | 47,888 | 48,641 | 48,020 |
| `decap_4` | 4,656 | 4,614 | 4,730 |
| `fill_2` | 5,980 | 5,776 | 7,290 |
| `fill_1` | 6,819 | 6,453 | 7,308 |

| Stopped workload | Previous R5 (µW) | Standard fill trial (µW) | Final (µW) |
|---|---:|---:|---:|
| Slow | 153.191 | 153.080 | 152.969 |
| Typical | 198.451 | 198.595 | 198.150 |
| Fast | 349.673 | 351.103 | 349.448 |

The final design has more of both decoupling cell sizes than the baseline. The area metric excludes physical spacers and decoupling cells. All 1,143 new passive spacers have both supplies connected. Their locations and orientations match the original tie sites with a one-site horizontal offset.

## Preserving timing and power

- The flow screens the worst read and clock-enable paths from each SRAM bank independently. Six additional data repeaters receive stronger drive to protect setup, including a second repeater on the limiting output-enable path.
- The revised preview screens register inputs at 140 ps and SRAM inputs at 175 ps before rerouting. It uses 70 short and 12 long delay cells on unshared data nets with enough projected setup. The final extraction checks the actual routed paths.
- Six more clock buffers use ×1 drive in place of ×2. Five drive serial core balancing stages and one drives the always-on register tree. The 14 clock bypasses, primary route and gate connections are preserved.

| Corner | Hold before (ps) | Hold now (ps) | Setup before (ns) | Setup now (ns) | Fmax before (MHz) | Fmax now (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 596.48 | 654.69 | 1.8467 | 1.9081 | 67.48 | 67.76 |
| Typical | 307.44 | 326.35 | 6.6421 | 6.7539 | 109.06 | 109.48 |
| Fast | 126.03 | 135.14 | 8.8220 | 8.8981 | 167.61 | 168.61 |

Worst fast hold improved by 9.11 ps. The previous limiting path from `lane0.stream.phase[4]` to `lane0.stream.phase[3]` now has 216.03 ps. The new limiting path runs from `lane0.capture.width[9]` to `lane0.capture.width[11]`. The previous slow setup path from lane 1 high SRAM bit 21 to `lane1.timeout_pc[7]` now has 2.5625 ns of slack.

Both setup and hold have zero total negative slack in all three views. An independent timing replay checked 1,937 register data inputs, 296 SRAM inputs and 40 clock enables per corner. The least enable margins are 1.9081 ns of setup and 293.94 ps of hold. Both FIFO routes meet timing at 72 data destinations per direction, with at least 13.053 ns of setup and 311.01 ps of hold.

The period is 16.666 ns with 250 ps uncertainty, 20% I/O delays and early and late derates of 0.95 and 1.05. The IHP SG13CMOS5L views use 1.08 V at 125 °C, 1.20 V at 25 °C and 1.32 V at −40 °C for logic and −55 °C for SRAM. All three use nominal extracted interconnect. Fmax is the register-to-register STA estimate. Additional RC corners were outside the configured flow.

## Estimated core power

| Corner | Previous R5 (mW) | Area build (mW) | Change | Lower power |
|---|---:|---:|---:|---:|
| Slow | 0.578974 | 0.577035 | -0.33% | 17/17 |
| Typical | 0.731469 | 0.728944 | -0.35% | 17/17 |
| Fast | 1.015827 | 1.012744 | -0.30% | 17/17 |
| Mean | 0.775423 | 0.772908 | -0.32% | 51/51 |

Clock power changed from 0.355619 to 0.353127 mW (-0.70%). The raw OpenSTA totals were lower in 51 of 51 pairs. The new mean is 13.33% below the earlier matched Revision 4 mean of 0.891759 mW. The [power data](revision5-area-power.csv) include raw totals, adjusted estimates and group contributions.

Each mean equally weights 17 shared workloads with internal routing disabled, with equal corner weights for the aggregate. Percentage changes compare means. All eight top-level signal traces, SRAM transaction sequences, and core and interface clock edges matched. The independent baseline replay reproduced the archived totals. The analysis uses gate-level functional VCDs, extracted capacitance, propagated SRAM output activity and sampled access energy. Estimates exclude host loading, FIFO prefill, delay-dependent glitches, pads and board losses. Silicon measurements and other workload mixes may differ.

### UART-to-SPI bridge with routing enabled

A separate test sent 256 ordered bytes at 2 Mbaud through the internal FIFO route to a 5 MHz SPI transmitter. Both versions finished with empty FIFOs. Their eight top-level signal traces matched over all 76,960 cycles.

| Corner | Previous R5 (mW) | Area build (mW) | Change | New nJ/byte |
|---|---:|---:|---:|---:|
| Slow | 0.596533 | 0.594471 | -0.35% | 2.978 |
| Typical | 0.750060 | 0.747377 | -0.36% | 3.745 |
| Fast | 1.041956 | 1.038667 | -0.32% | 5.204 |

## Verification

- `make verify` passed 129 tool tests, 264 FIFO cases, 59 RTL tests, 40 formal assertions and 53 routed gate-level tests. A separate synthesis simulation passed all 53 tests. `make test-bridge` passed five tests including 256-byte transfers at 0.25, 0.5, 1 and 2 Mbaud.
- The 416 timed destinations downstream of a pruned delay have at least 143.136 ps against the local 110 ps guard. `make hold-report` checked the individual repairs. All final STA uses the routed netlist and extracted parasitics without preview overrides.
- Both supply rails, LVS, routing, antenna, overlap, electrical and parasitic coverage checks passed. All ten Tiny Tapeout prechecks passed, including KLayout DRC. GDS and OASIS matched across 28 layers after normalizing duplicate shapes and text orientation.
- The existing 40 lint warnings concern RTL power pins. The 424 initial grid warnings precede stripe extension. All 40 gates have both supplies connected in the powered netlist. The standalone LibreLane Magic and KLayout DRC steps remain disabled. LibreLane has no threshold for flagging wire-length outliers, and its IR-drop model lacks voltage source locations.
- For reproduction, run `make power` and `make power-audit CONTROL=/path/to/previous/routed/run` under WSL with both runs and PDKs accessible to the project tool wrapper.
