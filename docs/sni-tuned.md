# Ethernet TX launch timing at 60 MHz

This is the TX optimization baseline. The [post-trim hold repair](sni-hold.md)
retains this launch design and raises the fast hold minimum to 117.2 ps.

**The rerouted responder meets setup and hold at all three PVT corners
for 45–55% nominal duty and ±125 ps core edge jitter.** The narrowest
setup margin is 141 ps on the slow corner. Fast-corner hold has the
least headroom at 31.5 ps. The worst measured TX transition reaches the
PHY 26.398 ns before sampling, giving 1.698 ns beyond its 24.7 ns setup
requirement.

| Logic PVT | Previous setup | Optimized setup | Hold | PHY margin with skew | PHY margin at exactly 10 ns |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | −0.798 ns | +0.141 ns | +0.139 ns | +1.698 ns | +5.698 ns |
| Typical, 1.20 V, 25 °C | +0.814 ns | +1.390 ns | +0.206 ns | +1.975 ns | +5.975 ns |
| Fast, 1.32 V, −40 °C | +1.729 ns | +2.101 ns | +0.032 ns | +2.126 ns | +6.126 ns |

Both setup columns include the original 250 ps uncertainty in addition
to explicit core jitter. See the [corner results](sni-tuned.csv) and
[previous route](sni-core.md). The fast SRAM library uses −55 °C.

## What changed

The [physical optimization](../scripts/sni_launch.tcl) keeps each
two-stage TX clock synchronizer and the falling-edge packet-clock
launch. All four TXD and TX_EN launch inverters now tap their own packet
gate before the register balancing buffers. Earlier launch gives the
output paths more time but takes time from the incoming paths. Seven
local gates shorten the cancellation and drive logic. Nine equivalent
buffer taps and selected drive-strength and placement changes also
reduce delay. The serializer, CRC sequence, Rust programs, clock
frequency and production constraints are unchanged.

The [logic check](../scripts/sni_launch.py) compares the new and original
control functions for all 32 input combinations per lane and traces
the nine taps back to their original sources. The [clock tree check](../scripts/clock_trim.py)
verifies the four launch connections and the two stronger clock drivers
against the post-pruning netlist. Both lanes retain packet clock gating.

| Slow-corner setup at ±125 ps | Original limiting endpoint | Before | Same endpoint after | New limiting endpoint | Worst after |
| --- | --- | ---: | ---: | --- | ---: |
| 45% duty, short high | Lane 0 TX_EN register | −778 ps | +283 ps | Lane 1 TXD register | +191 ps |
| 55% duty, short low | Lane 0 TXD pin | −798 ps | +271 ps | Lane 1 output enable `uio_oe[5]` | +141 ps |

## Timing and frame checks

OpenSTA used the routed netlist and nominal extracted parasitics from
`runs/sni-tx-tuned`, propagated clocks, 0.95/1.05 timing derates and
the original 3.3332 ns output delay. Each edge can shift independently
from its ideal time. Opposing 125 ps shifts reduce the 16.666 ns period
to 16.416 ns and the critical high or low phase to 7.2497 ns. Separate
waveforms exercise each short phase. All 279 analyses passed, including
the old setup boundaries, with 2,298 setup and hold endpoints per run,
39 clock gates and 296 SRAM inputs. The minimum pulse width checks
passed. The 291 destinations screened during hold pruning still meet
the 110 ps margin required for that subset.

The SDF-derived simulations run `sni_match` on lane 1 and `sni_reply`
on lane 0. The external clocks retain ±8 ns jitter, four fixed ±100 ppm
frequency combinations, two opposing drift ramps and nine pulse-width
pairs. Each pad and mux path takes 5 ns ±2 ns. With independent skew
on the clock and data return, the TX loop can reach 14 ns. Separate
runs use complementary skews to hold the loop at exactly 10 ns.

The 2,106-case 45–55% sweep alternates the duty endpoints at ±125 ps
per core edge and covers every drift and pulse-width combination at
both settings. All 2,052 PINGs returned the complete 576-bit PONG
with CRC-32 bytes `2b 17 04 62` in wire order. The 27 bad-FCS and
27 unrelated DROP requests produced no reply. The audit checks the
RX data and CRC, output enables, every TX bit at both the setup
deadline and the sampling edge, pin release and rearming against
the RTL results and independent CRC calculations.

Another 264 tests target payload and FCS changes at integer duties
from 45% to 55% with 0, 50, 100 and 125 ps jitter. They place the
internal TX clock input 1 fs after an early core sampling edge,
delay the corresponding launch, and use an 83.990001 ns TX interval.
This produces the smallest measured margins in the table.

The full run also includes 240 complementary-skew cases and a repeat
of the 2,106-case 49–51% sweep with ±50 ps jitter. Across all 4,716
exchanges the audit found 4,584 correct PONGs, 66 bad-FCS rejections,
66 DROP rejections and zero late or stale samples. It checked 37,728,000
core periods and 550,080 TX pin changes. A host restart split the wide
sweep into two runs. One repeated exchange per stream matched across
all 18 streams and each counted once. All 24 directed reset replays
also matched.

## Reproducing the endpoints

Use the project environment and the local PDK, routed design and
SDF-derived models. From the repository root, run

```sh
python3 scripts/sni_core_sta.py --route runs/sni-tx-tuned --duties 45 55 --extra-jitter-ps 125
make -C test -f sni_core.mk SNI_SDF_DIR="$PWD/test/output/sni-tuned/sdf" SNI_BUILD_ROOT=sim_build/tuned SNI_CORE_MODELS="rtl slow typ fast" SNI_CORE_POINTS="45/125 55/125"
```

Use `SNI_PAD_MODE=balanced` for the exact 10 ns TX loop.
The local reports, interactive plots and replay inputs are under
`test/output/sni-tuned`. The route passed the router's DRC, antenna,
slew, capacitance and fanout checks. The resumed run retains the
pre-existing power-grid metric of 424 from the input checkpoint.
This timing study stops at post-route extraction and STA. Final GDS,
power integrity, analog pad behavior and metastability require separate
validation.
