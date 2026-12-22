# Why the SPI channels differ in power at 60 MHz

**The selected tree uses ×2 clock buffers with one ×8 buffer at the
main clock input.** In the study it reduced estimated
core power by 22.9–31.3% across 13 workloads at all three configured
PVT corners. Clock-group savings were 31.2–54.9%. This was the
lowest-power tree that passed both timing and electrical checks in
every comparison. The [production layout](physical.md) now implements
that choice. All reference values below use the preceding layout at
`5a0d4a5`.

| Single-channel SPI | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| Reference gap, channel 1 minus 0 | +39.09 µW | +48.49 µW | +61.52 µW |
| ×2 with ×8 input | +1.55 µW | +0.44 µW | +0.07 µW |

The tradeoff is a separate buffer-sizing step and 28 ps less fast
hold margin. For a configuration-only change, the ×8 root with the
×4, ×2 list saved 16.2–21.0% and left +0.142 ns of hold margin.

## Why SPI channel 1 costs more

The [power bench](../test/power_tb.v) sends the same eight loopback
bytes at 5 MHz with only the selected channel enabled. I compared the
two routed simulations after swapping the active four-bit pin group.
All 833 high phases matched for input, output, output enable and each
gated clock. The stopped channel never drove a pin or received a gated
pulse. Both active channels received 824 timing, 153 execution, eight
capture and seven RX storage pulses. The watchdog, loader and TX storage
clocks stayed low. The bench also checked both FIFO depths.

The difference starts in clock tree synthesis (CTS). The two sets of
38 timing registers occupy differently shaped regions. The placement
spans about 239 × 87 µm on channel 0 and 136 × 151 µm on channel 1.
OpenROAD built two three-stage timing trees with different branching
and drive strengths. Both have two additional dummy loads.

| Timing branch of the reference | Channel 0 | Channel 1 |
| --- | ---: | ---: |
| Root | 1 ×16 | 1 ×16 |
| Intermediate drivers | 2 ×8 | 4 ×8 |
| Last stage | 8 ×8 | 8 ×16 |
| Extracted wire capacitance, pin loads excluded | 0.1715 pF | 0.1143 pF |
| Active timing buffers and dummy loads | 85.92 µW | 131.57 µW |
| Whole clock group in the corresponding SPI run | 579.23 µW | 627.59 µW |
| Whole core in the corresponding SPI run | 1,003.00 µW | 1,051.50 µW |

I traced each gate output through the routed netlist and summed
OpenSTA instance power. The following differences use the same
physical cells in both simulations, including the inactive branch.
This includes the small leakage and residual switching estimates
on the inactive side. All values here use 1.20 V at 25 °C.

| Contribution to channel 1 minus channel 0 | µW |
| --- | ---: |
| Timing tree buffers and dummy loads | +45.628 |
| Capture tree buffers and dummy loads | +2.453 |
| Execution tree buffers and dummy loads | +0.374 |
| RX storage tree buffers | −0.011 |
| All integrated clock gates | −0.087 |
| Other clock branches including the common tree | 0.000 |
| **Clock group** | **+48.357** |
| Sequential cells | +2.567 |
| Combinational cells | −2.429 |
| SRAMs | 0.000 |
| **Total core difference** | **+48.494** |

The timing tree accounts for 94.1% of the core difference despite its
lower wire capacitance on channel 1. Of its 45.63 µW excess, 42.56 µW
is internal cell power and 3.07 µW is switching power. The larger
capture tree on channel 1 contributes relatively little during SPI
because it clocks just eight times. Group and instance totals are
independently rounded.

## Why tune the whole clock tree

The reference buffers and dummy loads upstream of the 14 gates and on
the ungated register and SRAM paths use 363.67 µW in each of the two
SPI runs and with both channels stopped. That is 61.5% of stopped
core power. The 27 latency-balancing buffers alone account for
119.83 µW of that common cost. Changes to just the SPI timing branch
would leave this cost in every workload.

I kept clock balancing enabled and changed which drive strengths CTS
could use. OpenROAD also uses the root cell on some last-stage
branches, as seen on channel 1. The list order matters because the
first cell is the sink buffer selected in these runs.

## Trial results at 60 MHz

Trial names give nominal root and sink drive strengths. The buffer
list shows the ordered strength choices passed to OpenROAD.

| Trial | CTS root | Buffer list | Input loads / 8 | Worst setup (ns) | Worst hold (ns) | Total savings | Typical SPI gap (µW) |
| --- | :---: | --- | ---: | ---: | ---: | ---: | ---: |
| Reference | ×16 | 8, 4, 2 | 2 | +2.3100 | +0.1391 | — | +48.49 |
| ×8 / ×8 | ×8 | 8, 4, 2 | 5 | +1.8575 | +0.0014 | 2.3–8.7% | +7.52 |
| ×8 / ×4 | ×8 | 4, 2 | 4 | +2.3855 | +0.1419 | 16.2–21.0% | +24.94 |
| ×4 / ×2 | ×4 | 2 | 10 **fail** | +2.4920 | +0.0796 | 22.7–29.8% | +10.29 |
| ×2 / ×2 | ×2 | 2 | 10 **fail** | +2.5492 | +0.0877 | 23.3–31.6% | -0.19 |
| ×8 / ×2 | ×8 | 2 | 5 | +2.3952 | -0.0135 **fail** | 20.3–26.9% | +32.37 |
| ×2 with ×8 input | ×2¹ | 2 | 5 | +2.3580 | +0.1110 | 22.9–31.3% | +0.44 |

¹ The input fix starts from the uniform ×2 tree and changes only
the main input clock buffer to ×8 before legalizing placement and
rerunning timing repair, routing and extraction. The separate input
delay chain stays at ×2.

Savings span 39 matched comparisons per trial. Each compares the same
workload and corner against the reference. The SPI gap is signed
channel 1 minus channel 0. A small gap alone can hide high power on
both channels.

The ×8 / ×8 result leaves 1.4 ps on the fast hold path from
`host_sync[5]` to channel 0 `tx_low[0]`.
The ×4 / ×2 and ×2 / ×2 layouts meet setup and hold. Both fail
the clock input fanout check in all three corners. On each, antenna
repair connected eight diodes to the input alongside two buffers.
The extracted fanout report for this port allows eight loads in total.
The ×8 / ×2 layout reduces input fanout to five, but the path from
`host_sync[5]` to channel 0 `half_tx` misses fast hold by 13.5 ps.
These three rows show the power tradeoffs of rejected configurations.

## Power by trial

Power columns use 1.20 V and 25 °C. The last column gives the full
range of clock-group savings across the 39 comparisons.

| Trial | Common buffers (µW) | Stopped (mW) | SPI 0 (mW) | SPI 1 (mW) | Dual SPI (mW) | Clock savings, all corners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference | 363.67 | 0.5916 | 1.0030 | 1.0515 | 1.4607 | — |
| ×8 / ×8 | 347.69 | 0.5755 | 0.9642 | 0.9717 | 1.3582 | 3.0–15.5% |
| ×8 / ×4 | 244.99 | 0.4717 | 0.8253 | 0.8502 | 1.2017 | 22.9–36.1% |
| ×4 / ×2 | 199.47 | 0.4255 | 0.7525 | 0.7628 | 1.0878 | 31.7–52.3% |
| ×2 / ×2 | 197.95 | 0.4239 | 0.7460 | 0.7459 | 1.0661 | 32.0–55.2% |
| ×8 / ×2 | 211.17 | 0.4374 | 0.7755 | 0.8078 | 1.1439 | 29.4–43.9% |
| ×2 with ×8 input | 201.89 | 0.4279 | 0.7498 | 0.7502 | 1.0700 | 31.2–54.9% |

## Power across all workloads with ×2 buffers and an ×8 input

Power is total core power in mW. The three savings columns use the
reference at the corresponding corner. See the [workload definitions](power.md#workloads).

| Workload | Typical reference | Typical trial | Slow savings | Typical savings | Fast savings |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stopped | 0.5916 | 0.4279 | 28.6% | 27.7% | 23.6% |
| TX wait | 0.5978 | 0.4337 | 28.3% | 27.4% | 23.4% |
| Pin guard | 0.5885 | 0.4250 | 28.6% | 27.8% | 23.7% |
| Capture | 1.5199 | 1.0550 | 30.9% | 30.6% | 28.9% |
| Deadline | 0.8510 | 0.5985 | 30.3% | 29.7% | 26.7% |
| Capture + deadline | 1.7841 | 1.2301 | 31.3% | 31.1% | 29.7% |
| PS/2 | 0.8297 | 0.5854 | 30.1% | 29.4% | 26.4% |
| Timed wait | 1.0957 | 0.7877 | 28.6% | 28.1% | 25.9% |
| UART | 1.1083 | 0.7998 | 28.4% | 27.8% | 25.6% |
| Pulses | 1.1552 | 0.8348 | 28.2% | 27.7% | 25.6% |
| SPI channel 0 | 1.0030 | 0.7498 | 25.8% | 25.2% | 22.9% |
| SPI channel 1 | 1.0515 | 0.7502 | 29.1% | 28.7% | 26.2% |
| Dual SPI | 1.4607 | 1.0700 | 27.1% | 26.7% | 25.1% |

### Extracted timing for the selected tree

All values are in ns. Gate columns are minima over 14 enable inputs.

| Corner | Setup | Hold | Gate setup | Gate hold | Setup skew | Hold skew |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V | +2.3580 | +0.6637 | +2.9563 | +1.4204 | +1.7204 | -0.9082 |
| Typical, 1.20 V | +7.7696 | +0.3283 | +8.1467 | +0.7956 | +1.1525 | -0.6684 |
| Fast, 1.32 V | +10.3568 | +0.1110 | +10.6831 | +0.4310 | +0.8358 | -0.5260 |

The selected layout has 413 ×2 buffers and a single ×8 buffer
on the clock tree. The typical timing-branch difference changes
from +45.63 µW to −1.75 µW. Channel 1 still has two extra intermediate
buffers, but its lower wire capacitance now offsets their cost. The
whole clock group is 1.55 µW lower on channel 1. The remaining logic
and sequential power difference leaves the core totals 0.44 µW apart.
That residual is too small to infer which lane would use less on silicon.

The common buffers drop from 363.67 to 201.89 µW. Within this group,
latency balancing uses 33 buffers drawing 69.39 µW. The extra cells
still cost less than the previous 27. Keeping clock gates and balancing
intact avoids any change to instruction timing or wake-up behavior.

### Timing tradeoffs

On the selected route, the worst slow setup path runs from channel 1
SRAM bit 51 to `lane1.tx[6]`. The fast hold path is the same
`host_sync[5]` to `lane0.half_tx` transfer that failed on ×8 / ×2.
The reference had +0.1391 ns of minimum hold slack. The selected tree
gives up 28 ps of that margin. Its reported slow setup skew increases
from 1.372 to 1.720 ns. Total utilization falls from 30.63% to 29.89%
inside the same 8 × 4 outline. Reducing clock frequency would not fix
a hold violation.

## Method and limits

* **Starting point.** Use the placed database from revision
  `5a0d4a5`, LibreLane 3.1.0rc1 and the IHP SG13CMOS5L PDK.
  The same detailed-placement database was used for every CTS run
  (SHA-256 prefix `7858dfdc76679d3b`). Hold repair, antenna diodes
  and routing can change downstream. The whole-chip differences
  include those effects.
* **Driver settings.** In a separate design directory set
  `CTS_ROOT_BUFFER` and `CTS_CLK_BUFFERS` using
  `sg13cmos5l_buf_N` for each strength above. Restart from
  `OpenROAD.CTS` using the saved detailed-placement state. Keep the
  75 µm spacing, half-tree non-default routing rule and all timing
  constraints. For the input fix, start from the uniform post-CTS
  database. On the primary `clk` net, change only `clkbuf_0_clk`
  from `sg13cmos5l_buf_2` to `sg13cmos5l_buf_8` with OpenDB
  `swapMaster`. Legalize and check placement, update both Verilog
  views, then resume at `OpenROAD.STAMidPNR-1`. The final input has
  two buffer pins and three antenna diodes. The production step
  finds the CTS buffer on the clock port and the layout checker
  verifies the buffer sizes after routing.
* **Timing.** Compare the resolved SDC commands with the reference
  at each corner. They match including the 16.666 ns clock, 0.25 ns
  uncertainty and 0.95 / 1.05 derates. The three configured library
  pairs are 1.08 V at 125 °C, 1.20 V at 25 °C and 1.32 V at −40 °C
  (fast SRAM at −55 °C). Each layout uses one nominal OpenRCX SPEF
  across those corners. These results do not cover independent RC
  extremes.
* **Verification.** The input fix passes the extracted setup, hold,
  gate-enable, pulse-width and period checks. Setup and hold TNS
  are zero at every corner. No slew, capacitance, fanout, filtered
  annotation, detailed-route, antenna or disconnected-pin violations
  remain on this route. The IR report confirms both rails connect.
  Each trial passed the same 31 gate-level functional tests. These
  tests cannot establish timing or electrical compliance on their own.
* **Power.** Run `make power` with `RUN` and `POWER_OUT` pointed
  at each isolated layout and results directory. All 13 workloads
  use fully annotated, zero-delay gate-level VCDs and post-route
  capacitances. All 36,650 reference and 36,682 selected pin activities
  were annotated. For branch attribution, save the two single-lane
  VCDs and run `report_power -instances [get_cells *] -digits 6`
  in the [power script](../scripts/power.tcl). Sum the buffers and
  dummy loads reachable from each gate output, stopping at register
  clock pins. Include each gate itself once when reconciling the
  totals. These estimates exclude host program loading, propagation
  delay glitches, pads and board power.

The experimental runs ended at post-route verification. The production
flow uses a [LibreLane step](../librelane_plugin_clock.py) with the
[OpenROAD sizing script](../scripts/clock_input.tcl). See the separate
[physical verification](physical.md) and [clock tree comparison](power-clock-tree.md)
for that build. The [shared gate comparison](power.md) covers the subsequent layout.
