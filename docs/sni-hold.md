# Ethernet responder after hold repair

**Minimum fast-corner hold slack rose from 31.534 ps to 117.209 ps.**
All 2,298 endpoints now clear the 110 ps hold target across all three
corners. The tightest remaining hold path has 7.209 ps of headroom
above that target.

| Logic corner | Hold before | Hold after | Worst setup after | PHY margin with skew | PHY margin at exactly 10 ns |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 138.506 ps | 149.007 ps | +0.142 ns | +1.689 ns | +5.689 ns |
| Typical, 1.20 V, 25 °C | 205.722 ps | 275.129 ps | +1.391 ns | +1.969 ns | +5.969 ns |
| Fast, 1.32 V, −40 °C | 31.534 ps | 117.209 ps | +2.101 ns | +2.122 ns | +6.122 ns |

The table uses 60 MHz, 45–55% nominal duty and ±125 ps of jitter on
each rising and falling edge. The PHY columns give the time in excess
of the 24.7 ns setup requirement. Compared with the [previous TX route](sni-tuned.md),
the minimum slow-corner PHY margin decreased by 9.3 ps. Slow-corner
core setup slack improved from 141.270 ps to 142.116 ps.

## Physical change

The three shortest paths on the previous route shared a data branch
feeding lane 0's transmit queue. Slowing that entire branch would
also have affected other loads. After the clock optimizations, the
[implementation flow](../librelane_plugin_hold.py) now extracts
parasitics a second time and [checks all three corners](../scripts/hold_margin.py)
before [inserting local delays](../scripts/pad_hold.tcl).

Each input selected for repair had less than 120 ps of hold slack,
including 10 ps for routing variation above the 110 ps target. The flow
requires at least 2 ns of setup slack, a single data load and an
unprotected internal net. It placed 36 non-inverting IHP delay cells
at 32 register inputs and four SRAM data inputs, then rerouted and
extracted the layout again. The repaired paths have at least 271.134 ps
of fast hold slack. The formerly critical register `_33003_/D` now has
271.134 ps. The new minimum occurs at `_31953_/D`.

The [connection check](../scripts/hold_eco.py) verifies each delay's
original driver and sink. Collapsing the 36 delays and ignoring
unconnected fill and decoupling cells reproduces the previous functional
netlist exactly. The launch clocks, RTL, Rust programs and production
timing constraints are unchanged. The design-wide hold check uses
the final extracted delays.

## Timing checks

OpenSTA checked each integer duty from 45% to 55% at three corners.
For each duty the analysis used the nominal waveform and two more
waveforms with the high and low phases shortened separately by 250 ps.
All 99 checks passed. The shortest tested phase was 7.2497 ns and the
shortest period was 16.416 ns. The original 250 ps of clock uncertainty
remained in place in addition to the explicit edge jitter. Propagated
clocks, 0.95/1.05 timing derates and 3.3332 ns I/O constraints remain
unchanged. Fast-corner SRAM uses −55 °C.

Each check covered 2,298 setup and hold endpoints, including 39 clock
gates and 296 SRAM inputs. Pulse width, routing, antenna, slew,
capacitance and fanout checks passed. The local run used nominal
extracted parasitics and stopped after post-route timing. The
[power-grid investigation](sni-grid.md) traced the 424 reported markers
to the step before SRAM stripe extension and rechecked this same route.
Final GDS checks, analog pad behavior and metastability are outside
this verification.

## Ethernet data and CRC

All 2,346 SDF-derived exchanges passed at ±125 ps core jitter. Every
one of the 2,280 replies matched the 576-bit PONG frame and Ethernet
CRC-32 bytes `2b 17 04 62` in wire order. All 33 corrupt frames and
33 unrelated DROP requests stayed silent. There were no late or stale
samples. The audit checked RX data and CRC progression, TX enables,
pin release and rearming. It decoded each reply at both the PHY setup
deadline and the rising edge and compared it with the RTL result and
an independent CRC calculation. All 24 standalone reset replays matched.

The Rust-compiled `sni_match` and `sni_reply` images matched their golden
binaries. The three timing models each ran 782 exchanges.

* The 2,106 phase cases repeated the previous route's external clock
  schedules, phases, core jitter seeds and wire data. Each corner ran
  351 cases at 45% duty and 351 at 55%. Both endpoints covered all
  nine RX/TX pulse-width pairs, ±8 ns external jitter, four fixed
  ±100 ppm frequency combinations and two opposing drift ramps.
* The pad model uses 5 ns ±2 ns per path. TX clock and data can
  each take 7 ns, giving a 14 ns loop. Another 108 cases used
  complementary skew to keep the TX loop at exactly 10 ns.
* At every integer duty from 45% to 55%, another 132 cases targeted
  payload and FCS transitions for both loop lengths. They placed
  the synchronized input arrival 1 fs after an early sampling edge
  and delayed the launch, using a shortest TX period of 83.990001 ns.

## Reproduction

With the local PDK, project environment, routed design and SDF-derived
models, run the following from the repository root.

```sh
python3 scripts/sni_core_sta.py --route runs/sni-tx-hold --duties 45 55 --extra-jitter-ps 125
make -C test -f sni_core.mk SNI_SDF_DIR="$PWD/test/output/sni-hold/sdf" \
    SNI_CORE_MODELS="rtl slow typ fast" SNI_CORE_POINTS="45/125 55/125"
```

Use `SNI_PAD_MODE=balanced` to hold the TX loop at exactly 10 ns.
The full [corner results](sni-hold.csv) were measured on
`runs/sni-tx-hold`. Detailed reports, replay scripts and raw traces
are stored locally in `test/output/sni-hold`.
