# Revision 5 dynamic power on the 6 × 4 tile

**Estimated dynamic power fell in all 51 workload and corner pairs.** The mean reduction is 3.31% for USB, 2.15% for Ethernet and 1.93% across all 17 workloads. The layout still fits in 24 tiles and meets 60 MHz. Worst setup and hold slack improved at each corner.

The comparison uses the 6 × 4 Revision 5 at `6ef5b06` (hardened at `b87ac31`) and the tuned layout at `4eae17a`. Synthesis, the first detailed route and the first extraction match, ignoring the extraction timestamp. The RTL, four SRAM banks, pinout, signoff constraints and 40 clock gates are unchanged.

## Power

These estimates weight the three corners equally. USB and Ethernet each include one transmit and one receive workload. The overall mean weights each of the 17 workloads equally. Internal FIFO routing is disabled for these measurements. The [per-workload CSV](revision5-dynamic-power.csv) includes the two layouts, Revision 4 reference data and the clock contribution.

| Dynamic power (µW) | Baseline | Tuned | Change |
|---|---:|---:|---:|
| USB data TX | 763.58 | 738.21 | −3.32% |
| USB RX | 767.52 | 742.18 | −3.30% |
| Ethernet frame TX | 1,153.53 | 1,128.55 | −2.17% |
| Ethernet RX | 1,053.61 | 1,031.07 | −2.14% |
| Other 13 workloads | 626.45 | 616.40 | −1.61% |
| All 17 workloads | 698.95 | 685.48 | −1.93% |

| Corner | Dynamic before (µW) | Dynamic tuned (µW) | Total before (µW) | Total tuned (µW) |
|---|---:|---:|---:|---:|
| Slow | 549.49 | 538.77 | 576.05 | 565.32 |
| Typical | 688.11 | 674.55 | 713.07 | 699.52 |
| Fast | 859.25 | 843.11 | 945.40 | 929.28 |
| Mean | 698.95 | 685.48 | 744.84 | 731.37 |

Mean internal power fell from 494.06 to 486.34 µW and switching power from 204.89 to 199.14 µW. Mean leakage rose slightly from 45.891 to 45.895 µW. Total power fell 1.81%. The independent raw OpenSTA mean fell from 740.87 to 727.40 µW.

### What changed

Each packet gate delivered 4,346 pulses over 4,352 cycles on USB data TX and 3,477 over 4,272 cycles on Ethernet RX. Those counts matched in both layouts. Clock distribution accounts for 13.13 µW of the 13.47 µW mean dynamic reduction. The OpenSTA clock group's internal and switching power fell from 283.37 to 270.24 µW. This calculation excludes leakage from the group's decoupling cells.

- Two lane 1 CRC gates now share the nearby seed and complement clock branch. Ten register clock pins moved to nearby branches under their existing gates. The lane 0 literal connection protects the byte shift hold path. Sixteen single-load packet stages use ×1 drive.
- Four always-on synchronizer parents each drive eight flops directly. This removes eight leaf buffers. Maximum allowed fanout remains ten.
- The sum of the extracted interconnect capacitances on the two packet gate output trees fell 9.04%, from 869.05 to 790.47 fF. The always-on buffer outputs fell 19.80%, from 119.58 to 95.90 fF. These are SPEF net totals, excluding library pin capacitance and the primary input net. Each tree ends at its next functional clock gates.

### Active UART-to-SPI bridge

The separate bridge run enables internal routing. It transferred 256 ordered bytes from 2 Mbaud UART to 5 MHz SPI in 76,960 cycles. Both FIFOs drained and all eight signal traces matched. Mean dynamic power fell 1.41%, from 713.37 to 703.31 µW. Mean total power fell 1.33%, from 759.28 to 749.22 µW.

| Corner | Dynamic before (µW) | Dynamic tuned (µW) | Total before (µW) | Total tuned (µW) | Tuned energy (nJ/byte) |
|---|---:|---:|---:|---:|---:|
| Slow | 562.13 | 554.05 | 588.73 | 580.64 | 2.909 |
| Typical | 700.49 | 690.28 | 725.46 | 715.25 | 3.584 |
| Fast | 877.50 | 865.58 | 963.66 | 951.76 | 4.769 |

## Timing

| Corner | Setup before (ns) | Setup tuned (ns) | Hold before (ps) | Hold tuned (ps) | Fmax before (MHz) | Fmax tuned (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| Slow | 1.9716 | 1.9772 | 705.85 | 713.81 | 68.05 | 68.08 |
| Typical | 6.7981 | 6.8064 | 358.08 | 361.65 | 109.58 | 109.62 |
| Fast | 8.9307 | 8.9366 | 153.77 | 155.06 | 168.45 | 168.46 |

Setup and hold total negative slack are zero throughout. The limiting slow setup path remains `lane0.sram_lo/A_DOUT[28]` to `lane0.context_gate/GATE`. Fast hold on the former limiting path from `lane0.stream.literal[16]` to `literal[8]` improved to 195.63 ps. The new limiting path runs from `lane0.stream.state[3]` to `literal[14]`.

Individual path margins moved in both directions. The minimum enable hold slack at `pin_sync[7]` to `interface_gate/GATE` fell from 184.22 to 172.13 ps at fast. The minimum FIFO hold slack fell from 335.73 to 335.00 ps. Both FIFO directions passed setup and hold at 72 destinations each per corner. Minimum FIFO setup slack increased from 11.300 to 11.303 ns. The minimum hold slack across 306 pruned destinations rose to 172.69 ps against a 110 ps guard.

STA uses 16.666 ns, 250 ps uncertainty, 20% I/O delays and 0.95/1.05 early/late derates. The IHP views use 1.08 V at 125 °C, 1.20 V at 25 °C and 1.32 V at −40 °C for logic and −55 °C for SRAM. All three use nominal extracted RC. The comparison does not cover additional interconnect corners.

## Area

| Metric | Baseline | Tuned |
|---|---:|---:|
| Footprint | 6 × 4 | 6 × 4 |
| Die dimensions (µm) | 1,289.28 × 710.64 | 1,289.28 × 710.64 |
| Standard cells (µm²) | 307,042 | 306,955 |
| SRAM (µm²) | 197,954 | 197,954 |
| Total placed area (µm²) | 504,996 | 504,909 |
| Core utilization | 55.9603% | 55.9507% |
| Clock buffers | 829 | 821 |

Both dies occupy 916,213.94 µm². Placed area excludes physical fill and decoupling cells. The net change of eight more ×1 buffers and sixteen fewer ×2 buffers saves 87.09 µm² by library geometry.

## Verification and scope

- `make verify` passed 138 tooling tests, 264 FIFO cases, 59 RTL tests, 40 formal assertions and 53 routed gate-level tests. Independent synthesis simulation passed 53 tests. All five bridge tests passed, including 256-byte sweeps from 0.25 to 2 Mbaud.
- Independent timing replay checked 1,937 registers, 296 SRAM input pins and 40 clock enables per corner. The final netlist audit reconstructed every clock move, leaf removal and drive change.
- LVS, placement, both supply rails, routing, antenna, electrical limits, parasitic coverage and all ten Tiny Tapeout prechecks passed, including KLayout DRC. GDS and OASIS matched across 28 layers and 247,416 instance placements after normalizing duplicate shapes and text orientation.
- The existing 40 lint warnings concern RTL power pins. All 40 gates have both supplies on the powered netlist. The initial grid check reported 424 warnings before stripe extension. Final VPWR and VGND checks passed. The standalone LibreLane Magic and KLayout DRC steps remain disabled. No wire-length threshold or voltage-source locations were specified, so continuity alone does not establish an IR-drop margin.
- The power replay reproduced the archived baseline, matched top-level traces and SRAM transactions, and compared all 40 gated clock waveforms across the 17 workloads and active bridge. Estimates use functional gate-level activity, extracted capacitance, propagated SRAM read activity and sampled access energy. They exclude host loading, prefill, delay-dependent glitches, pad and board losses. Silicon power may differ.

To reproduce the project checks under WSL, run `make verify`, `make test-bridge`, `make hold-report`, `make power` and `make power-audit CONTROL=/path/to/reference/run`. Make the archived reference and its PDK paths accessible to the tool wrapper.
