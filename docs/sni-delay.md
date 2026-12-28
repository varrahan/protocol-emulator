# Ethernet responder pad and mux delay

**15.761 ns round trip** is the largest passing 1 ps step across the three
routed logic corners under the modeled clock stress. At **15.762 ns** the
slow corner can miss the PHY's 24.7 ns TX setup requirement. The estimated
10 ns path leaves about **5.76 ns** for additional round-trip delay under
the same assumptions.

| Logic corner | Original phase grid, last pass | Stressed phase, last pass | First stressed miss | Margin at pass / miss |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 15.763 ns | 15.761 ns | 15.762 ns | +0.878 / −0.122 ps |
| Typical, 1.20 V, 25 °C | 16.422 ns | 16.416 ns | 16.417 ns | +0.818 / −0.182 ps |
| Fast, 1.32 V, −40 °C | 16.802 ns | 16.787 ns | 16.788 ns | +0.947 / −0.053 ps |

The last column gives the measured margin in directed SDF simulations.
Both a PONG bit and an FCS bit were tested separately. In each failing
case the PHY still saw the previous bit at the setup deadline. The new
bit arrived by the rising edge, so an edge-only comparison would have
passed. All 18 original and stressed boundary cases reproduced from reset.
See the [boundary measurements](sni-delay.csv).

## Why the phase matters

Input delay shifts TX_CLK relative to the core clock. An edge that moves
past a synchronizer sample can wait another 16.666 ns. Adding the minimum
margin from the [10 ns run](usb-ethernet.md#sni-launch-and-setup-margin)
to the original delay would therefore overestimate the limit.

For each change of data, TX_EN or output enable, the model finds which
core edge samples the preceding external TX tick and adds the measured
delay to the last pin transition. A separate bound allows a whole core
period of waiting after the tick reaches the synchronizer. The shortest
TX period is 83.990001 ns at +100 ppm with adjacent +8 ns and −8 ns
offsets. At the slow corner the worst internal latency, including that
wait and routed clock skew, is 43.528124 ns.

```text
  83.990001 ns   minimum external TX period
− 43.528124 ns   maximum internal latency
− 24.700000 ns   required setup at the PHY
──────────────
  15.761877 ns   remaining pad and mux budget
```

The stressed cases put an edge at the TX synchronizer input 1 fs after
its sampling edge, then apply the shortest TX period. That accounts for
the 1 fs difference between the measured and calculated margins. The
full delay calculation used equal input and output halves, including
half-picosecond values for odd totals. External phases stayed fixed
during the original grid sweep.

An additional 36 directed trials put the entire delay on the inputs,
put it all on the outputs, or rounded the input half down to whole
picoseconds as in the short regression. Repositioning TX_CLK for the
worst phase reproduced the same boundary in each case. A particular
fixed phase can still give different margins for different splits.

## Coverage and limits

The sweep covered 0–20 ns in 1 ps steps using a timing model calibrated
against the extracted gate traces. It evaluated 684 PING phase and pulse
width cases per corner at every step. Direct gate simulations checked
the tightest cases at 1 ns intervals and bracketed each limit to 1 ps.
The pin checks include the first driven bit and release.

Two full sets of 2,106 gate simulations passed. The first used each
corner's original grid limit. The second used **15.761 ns at all three
corners**. In each set all 2,052 PINGs returned the expected PONG and
CRC-32 (wire bytes `2B 17 04 62`) at both the setup deadline and the
TX rising edge. All 27 corrupt frames and 27 valid DROP frames stayed
silent. At 15.761 ns the tightest slow-corner margin was 1.418 ps on
the original grid and 0.878 ps with the added phase stress.

The paired Rust images ran `sni_reply` on lane 0 and `sni_match` on lane 1.
The [clock generator](../test/sni_clocks.py) used independent 10 MHz RX
and TX clocks, ±8 ns edge jitter, four fixed ±100 ppm combinations and
two opposing ramps. RX high targets were 35, 50 and 65 ns, with both
halves constrained to 35–65 ns. TX high times were 20, 25 and 30 ns.
Data and carrier changed 10 ns after RX falling edges.

To replay a row of the [measurement table](sni-delay.csv), generate
1,312 periods with `sni_pulses(rx_seed, PROFILES[profile_index], rx_high_fs)`.
Take the first RX rising edge at `rx_phase_fs` relative to a 60 MHz
core rising edge and the first TX edge at `tx_phase_fs` plus
`extra_cycles` core periods. Use a 16,666,000 fs core period, measure
from the PHY side of the delays and number edges from zero. The input
delay applies equally to both clocks, RXD and carrier. The return delay
applies to TXD, TX_EN and both output enables. The paired rows hold the
external phases fixed between adjacent delay steps.

The external timing sweep uses the existing 60 MHz falling-edge launch
route and nominal extracted parasitics. Core setup and hold slack stayed
positive in the [post-route timing reports](usb-ethernet.md#sni-launch-and-setup-margin).
The fast SRAM model uses −55 °C. The sub-picosecond margins describe the
digital simulation. Real pad skew, board effects, analog metastability,
core jitter and duty-cycle error require separate allowance. Keep design
margin below the observed limit.
