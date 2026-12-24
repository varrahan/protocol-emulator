# Revision 5 on the 6 × 4 tile

**Revision 5 fits in 24 tiles and closes at 60 MHz.** Compared with the 32-tile build, all six setup and hold margins improved. The 17-workload mean power fell at each configured corner. Nine individual workload and corner pairs consumed more power.

The reference is the 8 × 4 Revision 5 at `9463f31`, hardened at `dadf8d2`. The 6 × 4 layout is from `b87ac31`. The RTL, synthesized netlist, memory capacity, top-level interface, 40 clock gates and signoff constraints are unchanged.

## Floorplan and area

Three banks remain on the lower edge. Moving lane 1's high bank above its low bank lets both share the same power columns. The two banks face inward. The placement and repair scripts account for both pin orientations.

```text
8 × 4  ·  1,724.16 µm wide                   6 × 4  ·  1,289.28 µm wide
┌──────────┬──────────┬──────────┬──────────┐  ┌──────────┬──────────┬──────────┐
│                                          │  │                     │ L1 high  │
│                                          │  │                     └──────────┤
│      standard cells and routing          │  │   standard cells and routing   │
│                                          │  │                                │
├──────────┬──────────┬──────────┬──────────┤  ├──────────┬──────────┬──────────┤
│ L0 low   │ L0 high  │ L1 low   │ L1 high  │  │ L0 low   │ L0 high  │ L1 low   │
└──────────┴──────────┴──────────┴──────────┘  └──────────┴──────────┴──────────┘
```

Both templates are 710.64 µm high. The three lower banks start at x = 14.60, 441.72 and 868.84 µm, y = 3.78 µm, orientation FS. The upper bank starts at (868.84, 588.08) µm, orientation N.

| Metric | 8 × 4 | 6 × 4 | Change |
|---|---:|---:|---:|
| Allocated tiles | 32 | 24 | −25.00% |
| Footprint (µm²) | 1,225,257 | 916,214 | −25.22% |
| Standard cells (µm²) | 297,084 | 307,042 | +3.35% |
| SRAM (µm²) | 197,954 | 197,954 | unchanged |
| Total placed area (µm²) | 495,038 | 504,996 | +2.01% |
| Core utilization | 40.97% | 55.96% | +14.99 pp |
| Clock buffers | 812 | 829 | +17 |
| Always-on and shared core buffers | 68 | 60 | −8 |

The smaller template saves 309,043 µm² of footprint. It needs 9,958 µm² more standard cells, including 6,552 µm² in additional delay cells. The area metric excludes physical spacers and decoupling cells. The smaller gaps accommodate 23,381 eight-site and 4,545 four-site decoupling cells, down from 48,020 and 4,730. Check power integrity with the integrated supply network before relying on the reduced decoupling.

## Clock tree and timing

The compact tree has two long shared trunks. The flow bypasses 40 serial stages, keeps the gate taps and the primary ×8 route, and downsizes 759 buffers. It sizes 115 data drivers, isolates two long enable signals, and splits a branch where an antenna diode raised the fanout. The final audit checks the loads of all three split signals.

The first extraction screens 306 delay removals. Short paths receive 456 local delay cells across 391 inputs. The branch audit checks every added stage back from its destination. Sharing the inactive reset ties saves 1,147 drivers in 555 groups. The fill step skips any center sites occupied by an antenna diode. All 1,147 spacers fit on this route.

| Corner | Setup 8 × 4 (ns) | Setup 6 × 4 (ns) | Hold 8 × 4 (ps) | Hold 6 × 4 (ps) | Fmax 8 × 4 (MHz) | Fmax 6 × 4 (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 1.9081 | 1.9716 | 654.69 | 705.85 | 67.76 | 68.05 |
| Typical | 6.7539 | 6.7981 | 326.35 | 358.08 | 109.48 | 109.58 |
| Fast | 8.8981 | 8.9307 | 135.14 | 153.77 | 168.61 | 168.45 |

Setup and hold total negative slack are zero throughout. The slow setup limit is `lane0.sram_lo/A_DOUT[28]` to `lane0.context_gate/GATE`. The previous limiting read from the high bank now has 2.0877 ns of slack. The fast hold limit is `lane0.stream.literal[16]` to `lane0.stream.literal[8]`. The previous width-counter path now has 261.30 ps of slack.

The fast register-to-register Fmax estimate fell by 0.16 MHz. The worst fast setup path ends at an output enable, so the reported setup slack can improve independently. The slow view determines the minimum Fmax of 68.05 MHz.

STA uses a 16.666 ns period, 250 ps uncertainty, 20% I/O delays, and early and late derates of 0.95 and 1.05. The SG13CMOS5L views use 1.08 V at 125 °C, 1.20 V at 25 °C, and 1.32 V at −40 °C for logic and −55 °C for SRAM. All use nominal extracted RC. Other interconnect corners were outside this run.

## Estimated power

| Corner | 8 × 4 (mW) | 6 × 4 (mW) | Change | Lower power |
|---|---:|---:|---:|---:|
| Slow | 0.577035 | 0.576050 | −0.17% | 12/17 |
| Typical | 0.728944 | 0.713073 | −2.18% | 13/17 |
| Fast | 1.012744 | 0.945401 | −6.65% | 17/17 |
| Equal-weight mean | 0.772908 | 0.744841 | −3.63% | 42/51 |

Mean leakage fell from 77.76 to 45.89 µW, while dynamic power rose from 695.15 to 698.95 µW (+0.55%). OpenSTA's clock group includes decoupling-cell leakage. Its total fell from 0.353127 to 0.319262 mW. The raw OpenSTA total fell from 0.769126 to 0.740871 mW.

The increases occurred on USB data, USB receive, Ethernet frame transmit and Ethernet receive at slow and typical, plus SPI at slow. The largest increase was 3.31% on slow USB data. Every pair remains below its matched Revision 4 estimate. The aggregate is 16.48% below that earlier 0.891759 mW mean. Use the [per-workload measurements](revision5-tile-power.csv) to weight a specific usage mix.

The comparison equally weights 17 shared workloads with internal routing disabled and all three corners. It uses functional gate-level VCDs, extracted capacitance, propagated SRAM read activity and sampled SRAM access energy. The independent replay reproduced the archived reference. Top-level signal traces, SRAM transactions, and core and interface clock edges matched. Estimates exclude host loading, FIFO prefill, delay-dependent glitches, pads and board losses. Silicon measurements may differ.

### Active UART-to-SPI bridge

With internal routing enabled, each build passed 256 ordered bytes at 2 Mbaud to 5 MHz SPI over 76,960 cycles. Both FIFOs drained. All eight signal traces matched. Estimated mean power fell 4.31%, from 0.793505 to 0.759282 mW.

| Corner | 8 × 4 (mW) | 6 × 4 (mW) | Change | 6 × 4 (nJ/byte) |
|---|---:|---:|---:|---:|
| Slow | 0.594471 | 0.588729 | −0.97% | 2.950 |
| Typical | 0.747377 | 0.725458 | −2.93% | 3.635 |
| Fast | 1.038667 | 0.963659 | −7.22% | 4.828 |

## Verification

- `make verify` passed 132 tooling tests, 264 FIFO cases, 59 RTL tests, 40 formal assertions and 53 routed gate-level tests. Independent synthesis simulation passed 53 tests. `make test-bridge` passed all five tests, including 256-byte sweeps at 0.25, 0.5, 1 and 2 Mbaud.
- Independent STA replay covered 1,937 registers, 296 SRAM inputs and 40 enables at each corner. The least clock-enable margins are 1.9716 ns setup and 184.22 ps hold. Both internal FIFO routes passed at 72 data destinations per direction, with at least 11.300 ns setup and 335.73 ps hold. The minimum hold at a pruned destination is 153.77 ps against the local 110 ps guard.
- LVS, both supply rails, routing, antenna, placement, electrical limits and parasitic coverage passed. All ten Tiny Tapeout prechecks passed, including KLayout DRC. GDS and OASIS matched across 28 layers with identical placement of 247,389 instances after normalizing duplicate shapes and text orientation.
- The existing 40 lint warnings concern missing RTL power pins. All 40 clock gates have both supplies on the final powered netlist. Initial power checks reported 424 grid warnings before stripe extension. Final VPWR and VGND checks passed. Standalone LibreLane Magic and KLayout DRC remain disabled. No wire-length outlier threshold or voltage-source locations were specified. Rail continuity alone does not establish an IR-drop margin.
- To reproduce under WSL, run `make verify`, `make test-bridge`, `make hold-report`, `make power` and `make power-audit CONTROL=/path/to/reference/run` with both layouts and the PDK accessible to the tool wrapper.
