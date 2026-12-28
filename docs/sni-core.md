# Ethernet responder core clock timing before TX optimization

These results describe the earlier `sni-tx-mux` route. See the
[optimized TX launch measurements](sni-tuned.md) for the current route.

**45%–55% nominal duty with ±125 ps of edge jitter fails setup at
the slow corner.** At 45% duty the path into the falling-edge TX
enable register misses setup by 0.528 ns. At 55% duty the path from
the TX data register to `uio_out[1]` misses by 0.548 ns. Both numbers
use the original 250 ps clock uncertainty. Typical and fast pass.

**49%–51% nominal duty with ±50 ps of edge jitter passes at all three
corners**, even with the 250 ps kept in reserve. The minimum setup
slack in that test is only 18.8 ps. These are assumed clock tolerances
for characterization. Compare them with the clock source specification
before using this result for a board.

## Routed timing versus PHY timing

The [SNI driver](../src/packet_engine.v) launches on the falling core edge.
The high phase limits the time available for rising-edge logic to reach
the launch registers. The low phase limits the time from launch to the
next rising edge under the design's 3.3332 ns output delay constraint.
The external PHY has its own 24.7 ns setup requirement before a TX clock
edge. Correct frames at the PHY can coexist with a routed setup failure.

The table gives minimum slack in ns. The two setup columns and the PHY
column cover 45%–55% with ±125 ps per edge. The narrow setup column covers
49%–51% with ±50 ps. Positive values meet their respective requirements.

| Logic corner | SDC setup | Setup with reserve | Narrow setup with reserve | Hold | PHY setup |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | −0.548 | −0.798 | +0.019 | +0.141 | +0.679 |
| Typical, 1.20 V, 25 °C | +1.064 | +0.814 | +1.630 | +0.219 | +1.334 |
| Fast, 1.32 V, −40 °C | +1.979 | +1.729 | +2.546 | +0.065 | +1.705 |

See the [results by corner](sni-core.csv). The routed netlist and nominal
SPEF come from `runs/sni-tx-mux`. The fast SRAM library uses −55 °C.
OpenSTA checked 2,298 setup and 2,298 hold endpoints in each of 279 runs,
including all four launch registers, clock gates and SRAM inputs. The
original propagated clocks, 0.95/1.05 derates and I/O constraints remain
in place. No hold, minimum pulse width or electrical violations were found.

## Clock uncertainty

The nominal period is 16.666 ns. Each rising and falling edge can shift
by up to J relative to its own ideal timestamp. Two opposing shifts can
shorten a period or either phase by 2J. The first rising edge fixes the
time origin. The [clock driver](../test/sni_core_clock.py) combines seeded
random offsets with both signs of the worst interval errors every 64 cycles.

* **SDC setup** uses the original 250 ps budget. If that entire budget
  covers jitter, it accounts for ±125 ps per edge. This interpretation
  leaves no additional allowance for other sources of uncertainty.
* **Setup with reserve** retains 250 ps in addition to explicit jitter.
  Separate runs shorten the high or low phase by 2J, with period
  `16.666 ns − 2J` in each. This tests both limiting half-cycles without
  shortening the full period by 4J.

The setup boundaries below use extra checks spaced by 0.01 percentage
points around each limit. The smallest positive slack at these boundaries
is below 1 ps. The values describe the timing model and provide very
little operating margin.

| Peak jitter added to SDC | Lower fail | Lower pass | Upper pass | Upper fail |
| --- | ---: | ---: | ---: | ---: |
| 0 ps | 48.17% | 48.18% | 51.71% | 51.72% |
| ±50 ps | 48.77% | 48.78% | 51.11% | 51.12% |
| ±100 ps | 49.37% | 49.38% | 50.51% | 50.52% |
| ±125 ps | 49.67% | 49.68% | 50.21% | 50.22% |

## Ethernet stimulus and checks

**All 4,716 routed exchanges matched the expected frame or rejection.**
All 4,584 PING requests received the correct PONG and CRC at both
sample times. The 66 bad-FCS requests and 66 valid DROP requests stayed
silent. The audit verified 37,728,000 core cycles and 6,187,392 cycles
of each external clock.

| Minimum PHY setup margin | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| 45%–55%, ±125 ps, independent pads | +0.679 ns | +1.334 ns | +1.705 ns |
| 45%–55%, ±125 ps, exactly 10 ns | +4.679 ns | +5.334 ns | +5.705 ns |
| 49%–51%, ±50 ps, independent pads | +1.495 ns | +2.150 ns | +2.521 ns |
| 49%–51%, ±50 ps, exactly 10 ns | +5.495 ns | +6.150 ns | +6.521 ns |

The [external clocks](../test/sni_clocks.py) retain independent ±8 ns
edge jitter, all four combinations of fixed ±100 ppm error and two
opposing ramps. There are nine RX/TX width pairs. The [pad model](sni-skew.md)
uses 5 ns ±2 ns for each one-way path. With RX_CLK early and RXD and
carrier late, the external data lead at the die is at least 21 ns.
TX_CLK and TXD can both take 7 ns, giving a 14 ns total. Separate cases
hold each TX loop at exactly 10 ns by pairing a late clock with an early
return or vice versa.

Each of the two 702-case sweeps per corner alternates the two duty
endpoints across the phase matrix. Both endpoints cover all six drift
profiles and nine pulse-width pairs. An additional grid targets payload
and FCS transitions at each integer duty from 45% to 55% and 0, 50,
100 and 125 ps peak jitter. These tests place TX_CLK 1 fs after an early
core sampling edge and delay the corresponding launch. The shortest
external TX interval is 83.990001 ns.

The SDF-derived digital models use the two verified Rust images
`sni_match` and `sni_reply`. A reply must match the entire 576-bit wire
frame at both the setup deadline and the rising edge, including the
PONG data and FCS bytes `2b 17 04 62`. Bad-FCS requests and unrelated
DROP frames must leave the outputs idle. The simulations check pin
transitions, enables, receiver CRC progression and rearming. They do
not model metastability, analog pads or the consequences of internal
setup violations. Static timing is checked separately.

## Reproducing the checks

From the repository root with the project environment active, run the
short 15-frame regression at nominal and both pairs of stressed endpoints.

```sh
make -C test -f sni_core.mk
make -C test -f sni_core.mk SNI_CORE_MODELS="slow typ fast"
make -C test -f sni_core.mk SNI_PAD_MODE=balanced SNI_CORE_POINTS="45/125 51/50"
```

The default uses RTL. Timed runs require the per-corner `cells.v` and
`timed.v` generated from the existing SDF under
`test/output/sni-launch/sdf`. Set `SNI_SDF_DIR` to the absolute path
of that directory to rerun this earlier design.
Use `SNI_CORE_SEED` to change the deterministic jitter sequence.
A rerun of the static checks needs the routed design and local PDK.
The first command below returns a failure status for the slow corner.
The second checks the narrower limits with a separate jitter allowance.

```sh
python3 scripts/sni_core_sta.py --route runs/sni-tx-mux --duties 45 55
python3 scripts/sni_core_sta.py --route runs/sni-tx-mux --duties 49 51 --extra-jitter-ps 50
```

The full characterization, replay scripts and per-edge evidence are
in the local `test/output/sni-core` directory.
