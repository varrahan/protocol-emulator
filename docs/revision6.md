# Revision 6 at 60 MHz

> This report records the first Revision 6 layout. See the
> [revised clock tree and post-route results](revision6-active.md)
> for the active power fix. The original measurements below remain the baseline.

**Use automatic wake for channels that wait for a pin transition or for TX data.** At 50% duty the 6 × 4 Revision 6 layout improves setup and hold slack over the same-interface Revision 5 layout at all three corners. Power falls substantially during stable waits. A continuously busy peer keeps the shared clock running, and most active workloads use more power.

The primary comparison is the [merged Revision 5 layout](main-signoff.md) `e16d63a` with falling-edge Ethernet SNI transmit. The [earlier Revision 5 layout](revision5-margin.md) at `0084936` predates that interface. Both references use the same tile size, four SRAM banks and two FIFO directions. The results below separate them so the cost of adding SNI stays visible. Placement, clock sizing and data-path repairs also changed between layouts. The power deltas describe the complete routed designs.

## Power and clock activity

[Power by workload](revision6-power.csv) is estimated tile consumption in µW. The averages give equal weight to every workload and corner within a row. Percentage changes use the ratio of the means. The first 17 workloads retain the historical benchmark. The three new cases measure dual UART receive after a long idle gap.

| Workload set | Original 5 | Merged 5 | Revision 6 | Change vs merged 5 |
|---|---:|---:|---:|---:|
| Original 17, 51 pairs | 725.919 | 789.129 | 799.311 | +1.29% |
| Stable TX and pin waits | 311.407 | 359.534 | 206.444 | −42.58% |
| Other 14 original workloads, excluding stopped and both waits | 823.571 | 892.505 | 927.044 | +3.87% |
| Three new UART cases | 356.195 | 407.066 | 285.929 | −29.76% |
| All 20, 60 pairs | 670.461 | 731.819 | 722.303 | −1.30% |

Of the 51 historical pairs, 12 improve over merged Revision 5. Across all 60 pairs, 21 improve. Against original Revision 5, the historical mean rises 10.11% and the expanded mean rises 7.73%. Dynamic power compared with merged Revision 5 rises 1.40% on the historical set and falls 1.36% on the expanded set.

During the two stable waits, estimated clock-tree power falls from 238.193 to 84.946 µW. On the other 14 workloads it rises from 394.801 to 426.527 µW, accounting for about 92% of the active increase. In an illustrative mix of those 14 workloads and the two stable waits, the savings offset the active cost when about **18.4% of time** is spent in stable waits. This assumes equal time within each set and excludes stopped time. Use measured residence times for a deployment estimate.

### What programming a mask costs

Each 60,000-cycle UART test receives 0xA5 on each lane at 521 clocks per bit after a 54,790-cycle gap. Noise toggles lane 1's local P3 (chip P7) at 5 MHz during the gap. The last case adds that pin with `host.set_wake_mask(1, 0b1000)`. All five rows below use the typical corner. See [all measured edges](revision6-clocks.csv).

| Workload | Core pulses, merged 5 → 6 | Interface pulses, merged 5 → 6 | Power, merged 5 → 6 (µW) | Change |
|---|---:|---:|---:|---:|
| Waiting for TX | 1,024 → 2 | 0 → 0 | 337.628 → 185.765 | −44.98% |
| Waiting for a pin | 4,096 → 2 | 0 → 0 | 332.410 → 180.246 | −45.78% |
| Quiet UART | 60,000 → 4,952 | 8 → 8 | 364.728 → 227.129 | −37.73% |
| Noisy UART, automatic wake | 60,000 → 4,952 | 9,140 → 8 | 390.256 → 235.364 | −39.69% |
| Noisy UART, P7 enabled | 60,000 → 23,216 | 9,140 → 9,140 | 390.256 → 321.712 | −17.56% |

Adding P7 costs about 86 µW for the same UART traffic. Keep unneeded pins out of the extra mask. A running timeout keeps the core awake even if the input never changes. The timed guard case draws 542.250 µW at typical, up 8.16%.

The [separate UART-to-SPI bridge](revision6-bridge.csv) delivered 256 bytes in 76,960 cycles with identical SRAM activity. Typical energy per byte rises from 3.857 to 4.009 nJ (+3.95%). This workload is outside both averages.

Each comparison uses the same stimulus and measurement window with each layout's own netlist and SPEF. The [SRAM audit](sram-power-audit.md) checks activity propagation, observed clock pulses, operations and pin energy. All 20 logical memory logs match byte for byte across the three designs. Both Revision 5 replays reproduce all 51 published estimates to rounding. The CSV includes stock OpenSTA and corrected estimates. These are functional activity estimates with extracted loads. They exclude board and PHY consumption, external pull-ups and delay-induced glitch power.

## 60 MHz timing

The [timing comparison](revision6-timing.csv) uses a 16.666 ns period, 50% duty, 250 ps uncertainty, 3.3332 ns input and output delays, 6 fF output loads and 0.95/1.05 derates. Each route uses its own nominal extracted RC. The fast SRAM library uses −55 °C. All three Revision 6 views have zero setup and hold total negative slack.

| Corner | Setup, merged 5 → 6 (ns) | Hold, merged 5 → 6 (ps) | Last passing 50% point (MHz) |
|---|---:|---:|---:|
| Slow, 1.08 V, 125 °C | 0.288693 → 0.592040 | 748.067 → 759.941 | 62.15 → 64.59 |
| Typical, 1.20 V, 25 °C | 2.146086 → 2.246301 | 400.211 → 429.572 | 80.81 → 82.14 |
| Fast, 1.32 V, −40 °C | 3.013528 → 3.050837 | 201.974 → 206.901 | 93.99 → 94.65 |

The limiting slow setup path runs from `host_sync[3]` to the falling-edge `lane0.stream.sni_enable` register. For each corner, direct STA passed at the last point in the table and failed at the next 0.01 MHz increment with fixed I/O delays and uncertainty. This includes the half-cycle and pad paths. The slow single-clock summary of 69.641 MHz overstates the system limit. The fast hold margin above the project's 200 ps floor is **6.901 ps**.

All 18 clock-enable and FIFO floors pass. At each corner the clock audit checks 40 enables, both directions with 72 capture pins each, minimum pulse width and minimum period. The new tree contains 859 clock buffers, 40 gates and 1,950 flip-flops. The extracted hold repair placed 643 small buffers on 512 inputs, including selected short FIFO paths. All 904 protected clock routes stayed unchanged across this repair.

| Path group | Slow setup / hold (ns) | Typical setup / hold (ns) | Fast setup / hold (ns) |
|---|---:|---:|---:|
| Gate enable | 2.5973 / 1.1885 | 7.9359 / 0.6474 | 10.5163 / 0.2976 |
| RX0 → TX1 | 12.219667 / 1.462208 | 13.770923 / 0.814402 | 14.677238 / 0.456335 |
| RX1 → TX0 | 12.221173 / 1.878082 | 13.778058 / 1.065575 | 14.667185 / 0.619810 |

**Historical setup comparison.** Both Ethernet layouts in this report
missed the pre-SNI global setup floors from `b98fc7d` (1.977273,
6.808206 and 8.937719 ns). All physical, electrical and hold checks
passed. The [later reroute and timing audit](revision6-setup.md)
preserves the pre-SNI limits on full-cycle paths and uses this initial
Revision 6 build as the reference for half-cycle Ethernet paths.

The [clock duty sweep](revision6-duty.csv) passes 90 of 99 points, up from 79. All nine failures are slow setup. With standard uncertainty, all corners pass the sampled 47–55% high times, up from 49–53%. With an additional ±125 ps per edge, all corners pass 48–53%, up from 50–52%. The worst extra-jitter setup slack is +342 ps at 50% and −491 ps at 45%. These are one-percentage-point samples. Use a 50% clock. The full 45–55% specification is unsupported.

## Verification and reproduction

The RTL and host changes implement [per-channel wake masks](architecture.md#shared-and-interface-clock-gates) without changing the 64-bit instruction format. The host can enable extra pins after program load and before START. Command 7 with data 15 reports revision 6. Zero enables automatic wake only. A predicate or WATCH pin stays eligible regardless of the mask. Reset, deselection and CLEAR clear the corresponding masks. STOP preserves them. Both synchronizers stay live. Requests still receive the usual ACK, including commands rejected while running.

The clock gate closes only after both lanes are quiescent. A stable pin or TX miss may sleep if its successor is the same row. Transfers, packet activity and cooldown, measurements, active countdowns, FIFO moves and guards requiring immediate action keep the clock running. On wake the core observes the same synchronized samples as the continuously clocked implementation and refreshes pin history before the next row.

This applies the deadline constraint in [Alnoman and Anpalagan, §3, equation (12)](https://anpalagan.org/wp-content/uploads/2012/09/A08613907.pdf) at wire-protocol granularity. The RTL treats every required sample and scheduled action as a deadline and checks the two lanes directly. The wake policy and measurements are specific to this design.

### Checks

| Check | Result |
|---|---|
| Compiler and tools | 252 compiler tests, 285 tooling tests and 22 Rust tests passed. Golden images, lint and SRAM layout checks passed. |
| Protocol behavior | 71/71 RTL tests, 6/6 bridge tests, 264 FIFO cases and 5/5 RTL SNI runs passed. The Yosys packet-gating proof passed. |
| Routed design | 61/61 functional gate tests passed on the packaged netlist. |
| Timed Ethernet | 12/12 SDF-derived runs passed 15 packet cases each, including FCS rejection and ownership handoff. |
| Timing checks | All 18 clock and FIFO floors passed. All three pre-SNI global setup floors failed. |
| Physical design | Routing DRC, antenna, disconnected-pin, slew, capacitance, fanout, filtered unannotated net, standard extraction overlap and LVS error counts are zero. |
| Tiny Tapeout | 10/10 checks passed, including zero KLayout DRC markers across 332 categories. |

Timed Ethernet covered slow, typical and fast at 50% with no extra jitter and 45%, 50% and 55% with ±125 ps extra jitter. Pad offsets varied independently by up to ±2 ns. Passing packet traces at a particular duty do not establish timing closure for paths outside those traces. Use the static bounds above.

Both standard and direct-GDS Netgen runs matched uniquely, with SRAM interiors treated as black boxes. Direct GDS extraction reported 30 Magic overlap markers and six terminal warnings. An independent control containing only one PDK SRAM and two decap masters reproduced all 36 markers at identical coordinates. It also reproduced the SRAM extraction diagnostic involving `VSS!_uq0`. The GDS matches 64,985 placements, 186,713 via instances and 59 original masters. GDS and OASIS compare with zero polygon XOR across 28 layers and identical instance transforms, label text and positions. OASIS writes 308 rotated internal labels upright.

The packaged GDS SHA-256 is `43b6f927bf02f7d9c143580768feb08c135e6992a25d4378d8cba6b3d3daae70`. The timing, gate simulation and power inputs were checked against the final netlist and nominal SPEF as applicable.

The functional Icarus view schedules the two resettable IHP flip-flop models' sampled Q updates in the nonblocking region. This removes a zero-delay race across clock branches at the watchdog rollover. All power replays use the same model. The PDK, routed netlist and delay-annotated Ethernet models retain the original cell logic. Static timing uses the original Liberty files.

The first precheck reached the Verilog syntax step with a stale interpreter path in the isolated Yosys launcher. After correcting that local path, the full precheck passed on the same GDS and netlist.

### Physical build

The physical build uses LibreLane 3.1.0rc1 and IHP SG13CMOS5L `e73adb4045731ddec21634146d536380057f6a26`. The 6 × 4 outline and four SRAMs are unchanged. Standard cells occupy 317,709 µm² plus 197,954 µm² for SRAM, for 57.1424% core utilization. The total excluding fill rose 1.19% from 509,575 to 515,663 µm². Both rails pass connectivity. The worst modeled VPWR drop and VGND rise in mV are 0.165 / 0.194 at slow, 0.188 / 0.221 at typical and 0.217 / 0.250 at fast. These static estimates use the flow's default supply-source model and exclude package transients.

The local build used the uncommitted Revision 6 overlay on `454c760`. The TT metadata records that base commit. Use the archived changes and hashes to identify this build. The route reused the initial placement through step 49, then the first 12-iteration detailed-route database. It resumed detailed routing with four iterations, routed the pruned design with five, and allowed ten for the resized clocks. The last data repair used the normal 64-iteration ceiling. The final routing and antenna reports are clean. The placement-specific driver and clock checks deliberately stop if the synthesized topology changes. A clean run with different routing effort can produce different parasitics.

### Commands

The project verification stages were run independently so a historical setup failure could not skip packaging, simulation or precheck. With the pinned tools installed in WSL, use the following commands from the project root. Keep the two baseline routes in separate directories. For the original Revision 5 route, run `scripts/replay_power.py` again with the corresponding `--control` and a fresh `--folder`.

```sh
source .venv/bin/activate
export PDK=ihp-sg13cmos5l PDK_ROOT="$PWD/pdk" LIBRELANE_VERSION=3.1.0rc1
make check
make test-bridge
make test-packet-gates
make -C test -f sni_core.mk PROGRAMS_READY=1
make harden
# Run these independently after checking that LibreLane completed.
python scripts/check_layout.py
python scripts/check_clocks.py
python tt/tt_tool.py --pdk "$PDK" --print-stats --create-tt-submission
make precheck
make test-gl
python scripts/sni_core_sta.py --route runs/wokwi --duties {45..55}
python scripts/sni_core_sta.py --route runs/wokwi --duties {45..55} --extra-jitter-ps 125
make power-audit CONTROL=runs/merged5 RUN=runs/wokwi
python scripts/wake_report.py test/output/sram-audit/full
```

The sweep commands return nonzero for any failed point. The current
`make harden` runs the [path-specific checks](revision6-setup.md)
after routing and stops before packaging if any required check fails.
