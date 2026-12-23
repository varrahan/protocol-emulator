# Does splitting the SRAM save power?

**The four-bank layout reduces estimated core power in 50 of 51 comparisons.**
All 16 running workloads improve at all three configured PVT corners. The
exception is both channels stopped at slow PVT, where power rises by
**0.4304 µW**. The strongest case for the change is Ethernet. The weakest
active case is dual SPI.

The reference is the routed design with one 256 × 64 macro per lane.
The candidate has two independently clocked 256 × 32 macros per lane.
Both store 4 KiB in total and use the same 8 × 4 footprint. See the
[layout and 60 MHz timing results](sram-banks.md#final-extracted-timing)
and [51 matched pairs with component values](sram-power-audit.csv).

| Corner | Reference mean (mW) | Split mean (mW) | Change | Lower |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 0.687107 | 0.670454 | −2.42% | 16/17 |
| Typical, 1.20 V, 25 °C | 0.866731 | 0.845899 | −2.40% | 17/17 |
| Fast, 1.32 V, −40 °C logic, −55 °C SRAM | 1.189819 | 1.158924 | −2.60% | 17/17 |
| All 51 pairs | 0.914552 | 0.891759 | −2.49% | 50/51 |

These are estimates for the routed core from the IHP Liberty models and
functional gate activity at nominal interconnect RC. Each row gets equal
weight. The change is the ratio of mean powers minus one. A real application
requires time weights for its workload mix. The windows exclude program
loading and FIFO prefill. They also exclude pad and external PHY power,
board losses and glitches caused by propagation delays. Silicon measurements
would be needed to resolve the smallest differences.

## Results by workload

Each entry is the percent change from the reference at that corner.
Negative means the split layout consumes less power. The CSV also gives
both absolute powers in mW and the number of physical reads and writes.

| Workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Both stopped | **+0.26%** | −0.15% | −0.80% |
| Waiting for TX | −2.73% | −2.79% | −2.92% |
| UART TX | −1.57% | −1.61% | −1.80% |
| SPI, both | −0.25% | −0.25% | −0.53% |
| SPI, lane 0 | −0.49% | −0.50% | −0.83% |
| SPI, lane 1 | −1.41% | −1.43% | −1.67% |
| Pulse TX | −1.55% | −1.59% | −1.77% |
| Timed wait | −1.07% | −1.10% | −1.34% |
| Guard with deadline | −2.40% | −2.45% | −2.59% |
| Pin wait | −2.81% | −2.86% | −2.98% |
| Capture | −0.60% | −0.62% | −0.88% |
| Capture and deadline | −0.69% | −0.71% | −0.93% |
| PS/2 RX | −2.36% | −2.41% | −2.56% |
| USB TX | −2.65% | −2.62% | −2.80% |
| USB RX | −2.23% | −2.23% | −2.38% |
| Ethernet TX | −8.33% | −8.05% | −8.26% |
| Ethernet RX | −5.66% | −5.48% | −5.55% |

## Which part of the chip saves power?

The SRAMs themselves consume less power in the 12 USB and Ethernet cases.
They consume slightly more in the other 36 running cases because an
instruction fetch clocks two arrays. Outside the macros, the routed
design saves power in all 48 running cases. Those savings include the
clock and data nets driving the SRAMs and changes in placement and
clock-tree tuning. A reroute could change the smaller gains.

| Typical means (µW) | SRAM before | SRAM after | Rest of core before | Rest of core after |
| --- | ---: | ---: | ---: | ---: |
| USB and Ethernet, four workloads | 111.330 | 62.907 | 1,005.310 | 997.694 |
| Other 12 running workloads | 34.377 | 35.878 | 803.433 | 791.127 |
| All 17 including stopped | 50.485 | 40.150 | 816.246 | 805.749 |

Across all 51 pairs, mean dynamic power falls from 835.016 to
813.882 µW (−2.53%) and mean leakage falls from 79.537 to 77.877 µW
(−2.09%). Dynamic power decreases in every running case and increases
in all three stopped cases. Only leakage savings put the stopped
typical and fast totals below the reference.

## Why the original comparison changed

At typical PVT the raw OpenSTA comparison and the edge-counted comparison
gave opposite answers. The following sequence separates the causes.

| Typical mean over 17 workloads | Reference (mW) | Split (mW) | Change |
| --- | ---: | ---: | ---: |
| [Original OpenSTA reports](sram-banks-power.csv) | 0.82847 | 0.84964 | +2.56% |
| Original reports with clock energy sampled at edges | 0.87327 | 0.85126 | −2.52% |
| Clean window and full-width vectors, stock OpenSTA | 0.82006 | 0.84214 | +2.69% |
| Clean traces with only SRAM clock energy replaced | 0.86486 | 0.84395 | −2.42% |
| Clean traces with read activity restored and all SRAM terms checked | 0.86673 | 0.84590 | −2.40% |

### 1. Control duty and access counts answer different questions

The major error is the probability assigned to each conditional `A_CLK`
energy table. [OpenSTA's power calculation](https://github.com/The-OpenROAD-Project/OpenSTA/blob/master/power/Power.cc#L1796-L1844)
weights internal power by the duty of the Liberty `when` expression.
For this installation, the reported clock power is reproduced by multiplying
the individual probabilities of MEN, WEN and REN or their complements for
each condition, then weighting by the number of clock pulses. This loses
correlation between controls and between the controls and clock edges.

Dual SPI shows the effect. In the reference, each lane makes 25 reads in
833 cycles. MEN and REN are high together for 24.5 cycles. With
`p = 24.5 / 833` and WEN low, the independence approximation gives the
read condition probability `p²`. It also assigns weight to REN high with
MEN low, a state absent from the trace. The installed typical library gives
49.634 pJ for an enabled read and 0.3104 pJ for that spurious state.
The expected energy per pulse under this approximation is
`49.634 × p² + 0.3104 × p × (1 − p)` pJ. In reality the 50 physical reads
cost `50 × 49.634` pJ over 13.882778 µs in the model.

| Typical SRAM clock term (µW) | Pulses | Reads | Writes | Independent controls | Joint time fraction | Sampled at edges |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SPI, reference | 1,666 | 50 | 0 | 6.216 | 175.186 | 178.761 |
| SPI, split | 100 | 100 | 0 | 187.326 | 187.326 | 187.326 |
| Ethernet TX, reference | 8,544 | 154 | 120 | 8.374 | 214.278 | 214.278 |
| Ethernet TX, split | 308 | 188 | 120 | 111.653 | 112.955 | 125.048 |

Even the actual joint time fraction can miss the energy of a gated memory
because a rising edge selects a specific subset of cycles. With the split
layout, every physical clock pulse in these traces does useful work.
The energy calculation counts one rise per pulse. The falling-edge
entry and the disabled `000` entry are both zero in the installed tables.
The external clock network still consumes power.

| IHP access energy (pJ) | Read ×64 | Read ×32 | Write ×64 | Write ×32 |
| --- | ---: | ---: | ---: | ---: |
| Slow | 42.1424 | 21.9513 | 53.2937 | 28.0075 |
| Typical | 49.6340 | 26.0060 | 63.4365 | 33.4496 |
| Fast | 65.4461 | 34.0312 | 78.3768 | 41.2558 |

At typical PVT, fetching a 64-bit instruction from both halves costs
52.012 pJ, up 4.79%. A packet access that uses only one half costs close
to half as much as a full-width access. In dual SPI the SRAM clock term
rises by 8.56 µW, while the rest of the chip and other SRAM terms save
11.67 µW. For Ethernet TX the clock term alone falls by 89.23 µW.

### 2. Ending a dump changes the waveform

Icarus writes unknowns when `$dumpoff` executes. The [OpenSTA VCD reader](https://github.com/The-OpenROAD-Project/OpenSTA/blob/master/power/VcdReader.cc#L99-L119)
can count a transition to an unknown as partial activity. The old window
also ended in the same time slot as the last falling edge. This biased short
tests and introduced artificial activity even on stopped clocks.

The [bench](../test/power_tb.v) now lets the last edge settle for 1 ps.
The [normalizer](../scripts/power_vcd.py) excludes that extra timestamp
and everything from dump-off onward. It requires an integer number of
16,666 ps periods. At typical PVT, the reference stopped result drops from
231.036 to 214.143 µW and the split result from 229.968 to 213.818 µW.

The installed OpenSTA 3.1.0 reader also miscounted some compact Icarus vectors.
In reference dual SPI, `lane0.sram/A_ADDR` bits 0 through 7 showed
`16, 0, 16, 16, 16, 16, 16, 16` transitions. Expanding values to declared
width gave `16, 16, 0, 0, 0, 0, 0, 0`, matching the independent trace.
The average effect of expansion alone was under 0.025 µW per layout at
typical PVT. These observations are specific to this installed build.

### 3. Full annotation did not guarantee output switching

Both original reports said zero unannotated pins, yet the macro switching
column was zero even on active reads. On reference dual SPI the VCD reader
logged 17 transitions on `lane0.sram/A_DOUT[8]`. The power calculation
used zero for this pin. In that trace 359 output densities disagreed,
including downstream logic. The issue is consistent with the treatment
of clock-to-output arcs in [OpenSTA activity propagation](https://github.com/The-OpenROAD-Project/OpenSTA/blob/master/power/Power.cc#L565-L585).

For a separate power pass the driver copies the SRAM Liberty file into
the output directory and changes the single clock-to-output timing type
from `rising_edge` to `combinational`. This allows the reader's activity
to reach the output pins and their fanout. All input energy, leakage,
capacitance and slew tables are retained. **This diagnostic copy is never
used for STA, implementation or signoff.** It changes the grouping of some
logic into the clock bucket. Only the sum outside the macro is taken from
this pass. As a check, using WEN as the traversal source instead gave the
same reported total for both layouts in typical dual SPI and Ethernet TX.

All 102 activity comparisons checked the density at VCD import against
the density used in switching power, within the three significant digits
of the diagnostic output. The reference has 66,359 annotated pins and
22,212 driver checks per report. The split design has 67,029 and 22,427.
Both include all 128 SRAM data output bits.

## How the audited total is calculated

1. Replay the same [17 programs and windows](../test/power_cases.txt) on
   both routed netlists. Match logical access sequences including cycle,
   lane, address, direction, write mask and selected write data. Compare
   physical clock edges and pre-edge controls in the VCD against a separate
   Icarus probe on each SRAM. All 34 simulations passed.
2. Use each layout's nominal SPEF, matching SDC and corner libraries. Run
   stock OpenSTA, then [repeat with only clock energy removed](../scripts/sram_energy.py).
   The inferred clock term agrees with the independent-probability formula
   to within 0.3 nW across all 102 reports. Two independent edge readers
   agree on the counted energy.
3. Take total power minus the entire macro group from the output traversal
   pass. Add the macro once, as the sum of clock energy per observed access,
   directional energy for changing inputs, output switching and leakage.
   For simultaneous MEN and data changes average the before and after
   energies. Use half weight for transitions involving unknowns.
4. Compute output switching as `0.5 × C × V² × transitions / duration`
   on each extracted net up to its first receivers. Use the higher reported
   load for the point estimate. The check against the tool uses its observed
   full weight on changes involving a vector X. In reference Ethernet TX
   that convention adds 0.014 µW at typical PVT. The pass already includes
   switching after the first receiver.

### What remains uncertain

The [CSV](sram-power-audit.csv) uses `stock` for the clean OpenSTA run,
`edge_only` for the clock substitution, `propagated` for the traversal
pass and `estimate` for the audited total. `logic` includes everything
outside the macros. `sram` includes the macro leakage in `leakage`.
`chip_leakage` covers the entire core, and `dynamic` is the sum of
`internal` and `switching`. `independent`, `joint` and `clock` are alternative
estimates of the same clock term. `pulses`, `reads` and `writes` count
physical events. Positive sensitivity margins mean the split design saves
power under that test.

For the pin sensitivity check, assign the reference its lower input
energy and load, ignore its uncertain transitions and give the split
design the opposite assumptions. All 48 active comparisons still save
power. Decreasing the reference SRAM clock energies by a further 1% and
increasing the split energies by 1% leaves 46 of the 48 active comparisons
lower. Dual SPI at slow and typical PVT reverses. These perturbations
are diagnostic choices, with no implied confidence level. They do not
bound standard-cell modeling error or glitch power.

## Why stopped power rises at slow PVT

Both layouts have zero SRAM clock pulses and equal aggregate memory
leakage to report precision. The ordinary clean OpenSTA reports give
the following changes in µW for the split layout. The only switching
term when stopped is in the clock network.

| Corner | Internal | Clock switching | Leakage | Total |
| --- | ---: | ---: | ---: | ---: |
| Slow | −0.5981 | +1.1930 | −0.1646 | **+0.4304** |
| Typical | −0.7702 | +1.4590 | −1.0135 | −0.3248 |
| Fast | −0.9286 | +1.7439 | −3.7934 | −2.9780 |

Extending the stopped test from 1,024 to 8,192 cycles reproduced the
same six reported totals. At slow PVT the extra clock switching is
equivalent to approximately 17 fF of additional load toggling each cycle.
The change includes clock-tree and placement differences between the
two routed designs. The comparison cannot isolate the effect of the
bank count alone.

For a slow-corner workload mix with equal time among the 16 active
cases, active operation saves 17.72 µW on average. That offsets the
idle penalty when the chip is active more than 2.37% of the time.
A chip spending nearly all its time stopped needs its own time-weighted
comparison. Reducing the always-running clock load is the direct target
for eliminating this regression.

## Reproduction in WSL

Use the repository's [tool setup](../README.md) and preserve both
routed runs. Each needs its resolved configuration, netlist, nominal
SPEF, corner constraints and the matching PDK. The saved reference in
this workspace is `.tools/sram-banks/previous/routed`. The new design
uses `runs/wokwi`. Both are local build artifacts.

```sh
make test-tools
make power-audit CONTROL=.tools/sram-banks/previous/routed
```

The [replay driver](../scripts/replay_power.py) writes several GB of
traces and detailed OpenSTA diagnostics under `test/output/sram-audit/full`.
The [comparison script](../scripts/sram_audit.py) checks all pairs and writes
`comparison.csv` there. Its checks depend on the debug messages of the
bundled OpenSTA 3.1.0. For a standalone rerun of the comparison, use
`python scripts/sram_audit.py --control .tools/sram-banks/previous/routed`
in the activated project environment.

`make power` remains a stock OpenSTA report with the corrected VCD
window and vector widths. Use the paired audit for the conclusions here.
