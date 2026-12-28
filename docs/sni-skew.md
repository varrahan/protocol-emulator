# Ethernet responder pad skew

With the [10 ns pad and mux estimate](sni-delay.md) split into two
nominal 5 ns delays, the last passing whole-picosecond setting across
all three corners is **±2.880 ns per path**. A separate sweep in 1 ps
steps of peak-to-peak skew found a **5.761 ns spread** when the delays
are centered on 5 ns. At 5.762 ns the slow corner missed TX setup.

| Logic corner | Last pass per pad | First miss per pad | Last passing spread | First failing spread |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | ±2.880 ns | ±2.881 ns | 5.761 ns | 5.762 ns |
| Typical, 1.20 V, 25 °C | ±3.208 ns | ±3.209 ns | 6.416 ns | 6.417 ns |
| Fast, 1.32 V, −40 °C | ±3.393 ns | ±3.394 ns | 6.787 ns | 6.788 ns |

A spread of 5.761 ns corresponds to delays between 2.1195 ns and
7.8805 ns. The half-picosecond endpoints explain the difference
between the two step sizes. The absolute delays matter. Two paths
can have no mismatch and still both be too slow.

## What consumes the budget

The clock travels from the PHY into the die. The data and enables
travel back. A late TX clock and late TXD therefore **add** their
delays. If every path can move independently by up to `s`, the maximum
TX loop is `10 ns + 2s`. For an exactly compensated loop, the TX return
delay decreases by the amount added to TX_CLK. That keeps their sum
at 10 ns, even at the 0 ns and 10 ns endpoints.

**With the TX loop fixed at exactly 10 ns, the full 10 ns spread
passed** across all three corners. That exhausts the possible range
for two nonnegative delays with this sum. The worst directed TX
margin was +5.761878 ns. This result depends on compensation between
the paths.

The shortest clock period in the [stress generator](../test/sni_clocks.py)
is 83.990001 ns. At the slow corner the latest internal TXD transition
takes 43.528124 ns, including a full core period of waiting for the first
synchronizer sample. With 24.7 ns required for setup, the remaining margin
is `5.761877 ns − 2s`. For example, ±2 ns per pad leaves about 1.762 ns.
At ±2.880 ns less than 2 ps remains. Use a smaller value for a physical
design that needs margin.

The tested limits include targeted phases where TX_CLK reaches its
first synchronizer 1 fs after the sampling edge immediately before a
short TX period. Separate trials placed the critical transition in PONG
and in the FCS. At ±2.881 ns the slow-corner bit arrived 0.122 ps after
the deadline. It was correct at the rising edge. A CRC computed only
from that edge would have missed the setup failure.

## Method

The paired Rust images ran on the existing 60 MHz [falling-edge launch
route](usb-ethernet.md#sni-launch-and-setup-margin). The external clocks
ran independently at nominal 10 MHz with ±8 ns edge jitter, four fixed
combinations of ±100 ppm error and two opposing ramps. RX high targets
were 35, 50 and 65 ns with both halves bounded to 35–65 ns. RXD and
carrier changed 10 ns after falling edges. TX high times were 20, 25
and 30 ns.

The model swept each per-pad bound from 0 to 5 ns in 1 ps steps. For
each original PING it split the range at synchronizer sampling changes,
including changes in the first eligible TX tick after carrier release.
It used separate routed rise and fall delays for TXD, TX_EN and the two
output enables. The minimum original-grid margins remained positive up
to ±2.881 ns, ±3.211 ns and ±3.401 ns, respectively. The table above
includes the additional phases between grid points.

Each of two full gate runs passed all 2,106 exchanges. The first set
RX_CLK and the enables to 2.120 ns and RXD, carrier, TX_CLK and TXD
to 7.880 ns. The second rotated through 16 combinations of 0 and
10 ns delays on the four inputs, compensating each TX return. In each
run all 2,052 PONGs matched at both the setup deadline and the rising
edge, including the CRC-32 (wire bytes `2B 17 04 62`). All 27 bad-FCS
requests and 27 valid DROP frames stayed silent.

Another 306 gate trials checked individual pins, mixed delays,
additional phases and both sides of the predicted limits. The 62
over-limit replies had 90 stale pin samples at the deadline, including
12 FCS bits. All 18 isolated boundary replays reproduced the original
timing after reset. RX, TX and CRC decisions at the rising edge agreed
with the RTL reference throughout.

The [measurement table](sni-skew.csv) records the individual SDF cases.
`RC`, `RD`, `CR` and `TC` give the delays on RX_CLK, RXD, carrier and
TX_CLK. `TD`, `TE`, `OD` and `OE` give the delays on TXD, TX_EN, the TXD
output enable and the TX_EN output enable. All eight values are in fs.
Use `sni_pulses(rx_seed, PROFILES[profile_index], rx_high_fs)` for the
1,312 cycles. Phases are relative to a core rising edge. Add
`extra_cycles` periods of 16.666 ns to the TX phase. Edge numbers start
at zero. An early sample is taken 24.7 ns before the PHY rising edge.

## Run a short regression

From the repository root with the simulation environment active, run
the [paired regression](../test/README.md#packet-checks) through the
[pad model](../test/sni_skew_tb.v).

```sh
make -C test -f sni_skew.mk SNI_PAD_SKEW_PS=2880
make -C test -f sni_skew.mk SNI_PAD_MODE=balanced SNI_PAD_SKEW_PS=5000
make -C test -f sni_skew.mk SNI_PAD_MODE=reverse SNI_PAD_SKEW_PS=5000
```

The [skew makefile](../test/sni_skew.mk) uses the regular 15-case
jitter and drift test. The default `independent` mode delays RXD and
carrier relative to RX_CLK and puts TX_CLK and TXD on the slow side,
with both output enables and TX_EN on the fast side. `balanced` and
`reverse` keep every TX loop at 10 ns and exchange the fast and slow
directions. The Verilog wrapper supplies all delays, so the Python
driver reports zero additional delay. The final `SNI pads` line lists
the applied values in ps. The short RTL test exercises the model and
frame checks. The corner limits require the routed delays and directed
phases.

These are digital limits for static offsets, nominal parasitics and a
16.666 ns core period. The fast SRAM model uses −55 °C. Edge-dependent
pad distortion, analog metastability, board delays and core clock
jitter remain outside the model.
