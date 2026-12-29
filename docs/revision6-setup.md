# Revision 6 setup paths by clock edge

**The [rerouted design](revision6-drive-setup.csv) passes `make check-layout`
at 60 MHz and 50% duty.** All 18 setup groups and all 18 clock-enable
and FIFO checks pass. The smallest setup margin above its applicable
floor is 14.524 ps. No timing exception, period, duty, uncertainty, derate,
pad load or I/O delay changed.

## Release criteria

The [checker](../scripts/setup_paths.py) compares all 2,324 endpoint and
clock-edge combinations in each corner. The 2,310 same-edge checks keep
the full-cycle setup floors from `b98fc7d`. The 14 opposite-edge checks
use the initial Revision 6 setup floors. An output driven on both edges
must pass both comparisons. The independent design-wide Revision 6
setup check, both sets of hold floors and the clock-enable, FIFO and
electrical checks remain mandatory.

| Corner | Full-cycle floor (ns) | Full-cycle margin (ps) | Half-cycle floor (ns) | Half-cycle margin (ps) |
|---|---:|---:|---:|---:|
| Slow | 1.977273 | +607.150 | 0.592040 | +176.511 |
| Typical | 6.808206 | +34.145 | 2.246301 | +14.619 |
| Fast | 8.937719 | +41.002 | 3.050837 | +14.524 |

For comparison, applying the old full-cycle floor to the worst path
regardless of edge yields −1.208722 ns slow, −4.547286 ns typical and
−5.872359 ns fast. The checker prints these historical differences as
diagnostics. The [clock budget](#what-the-clock-edges-change) explains
why that comparison cannot describe the Ethernet paths.

## Output driver repair

| Corner | Historical setup floor (ns) | Full cycle before → after (ns) | Half cycle after (ns) | Hold after (ns) |
|---|---:|---:|---:|---:|
| Slow | 1.977273 | 2.584423 → 2.584423 | 0.768551 | 0.848821 |
| Typical | 6.808206 | 6.561677 → 6.842351 | 2.260920 | 0.446273 |
| Fast | 8.937719 | 8.772551 → 8.978721 | 3.065361 | 0.212165 |

The worst full-cycle paths to `uio_out[5]` and `uio_out[6]` started at
`lane1.stream.mode[1]`. The path to `uio_oe[6]` started at
`lane1.stream.framed`. Five repeaters on the shared logic now use
×2 drive. Three moved left by one 0.48 µm site. All five occupy the
same rows. The [plan](../scripts/margin_hold.py) checks both signal names
on each repeater. The [routing step](../scripts/recover_hold.tcl) resizes
them alongside the existing hold repairs and checks placement.

| Output | Typical before → after (ns) | Fast before → after (ns) |
|---|---:|---:|
| `uio_out[5]` | 6.561677 → 6.972082 | 8.772551 → 9.048881 |
| `uio_out[6]` | 6.632597 → 6.914006 | 8.830798 → 9.023648 |
| `uio_oe[6]` | 6.667362 → 7.024781 | 8.852886 → 9.089882 |

The new limit at both typical and fast is `uio_out[7]`. The fast hold
margin above 200 ps fell from 13.854 ps to 12.165 ps. The build
reused the active route through the extraction at step 58. From
`Project.MarginHold` onward the physical flow ran again, including
detailed routing, extraction and three-corner STA. The hold plan
still contains 1,314 buffers on 801 inputs. The audit compared all
855 protected clock routes and 18 clock-enable and FIFO margins.

The first trial shorted `_11545_` to lane 1's symbol clock. Both the
detailed router and Tiny Tapeout precheck passed that trial. Netgen
detected the merged nets. Mirroring `fanout1419` left to right moved its
input via from x = 490.08 µm to x = 488.64 µm, leaving the fixed clock
at x = 490.08 µm. The [track check](../scripts/margin_hold.py) rejects the
original geometry and checks both pin tracks on all five buffers.

## Verification

The GDS SHA-256 is
`64c5a051a6f9728d64f1c9512939e7ec88898cfb1f006c609259c4f5d1937511`.
The route reused step 58 of the [active layout](revision6-active.md)
with the same six RTL files and IHP PDK revision. The power estimates in
that report refer to the older layout.

- The final route has zero router, antenna, electrical, setup, hold or
  standard LVS violations. The closest clock or FIFO comparison is
  RX0 → TX1 hold at typical, 0.772161 ns against a 0.769633 ns floor.
  Worst static VPWR drop and VGND rise were 0.215 and 0.255 mV
  respectively across the three corners, using the default supply
  model without board-level voltage source locations.
- Netgen matched both the standard extraction and direct GDS extraction
  uniquely, with SRAM interiors treated as black boxes. Direct extraction
  reported 30 overlap markers and six terminal warnings. A separate
  control containing only a PDK SRAM and two decoupling cells reproduced
  all 36 at the same coordinates, including the SRAM `VSS!_uq0` diagnostic.
- The GDS matches 65,336 placements, 189,533 vias and 59 original cell
  masters. GDS and OASIS match on all 28 layers by polygon XOR, instance
  transforms, label text and position. OASIS writes 308 labels upright.
  Tiny Tapeout precheck passed all 10 checks on this GDS, including the
  KLayout SG13CMOS5L design-rule check.
- All 67 functional gate tests and 12 delay-annotated Ethernet runs passed.
  The tested gate netlist matches the packaged Verilog byte for byte.
  Re-exporting delays with the final constraints and parasitics produced
  identical SDF files for all three corners.
- Both the RTL suite and the sleep comparison passed 77 of 77 tests.
  The 264 FIFO cases, 24 Rust tests, 611 Python tests, packet gating
  proof and formal checks passed. All six deliberately faulty variants
  produced counterexamples.
- The [60 MHz duty sweep](revision6-drive-duty.csv) passed 93 of 99 points,
  retaining every previously passing point. At 50% duty the worst setup
  slack with an extra ±125 ps of jitter per edge was +0.518551 ns.
  Six slow-corner stress points failed outside the supported 50% duty.
  The worst was −0.314749 ns at 45% with a shortened high phase.
  The Ethernet test vectors cover a subset of static timing paths.

## Baseline route

The [earlier active Revision 6 route](revision6-active.md) meets the 60 MHz timing
constraints at 50% duty. The global setup comparison with the design before
the Ethernet serial network interface (SNI) fails in all three corners.
The [extracted timing replay](revision6-setup.csv) identifies two causes.

## What the clock edges change

The four [Ethernet transmit registers](../src/packet_engine.v) sample on
the falling edge. At the configured 16.666 ns period, the time between
opposite edges is 8.333 ns. From the falling edge to a pad, subtract the
3.3332 ns output delay and 0.2500 ns uncertainty. That leaves 4.7498 ns
before the clock network, clock-to-Q, cells and wiring. The pre-SNI global
setup floors of 6.808206 ns typical and 8.937719 ns fast exceed this
budget. Even a zero-delay path to the pad would fail those comparisons.

The same eight pads also carry data launched on the rising edge. For each
lane these are P1 and P2 data and output enable. A report with one path per
endpoint can hide a full-cycle regression behind a more critical half-cycle
path. The replay asks OpenSTA for all four combinations of launch and
capture edges separately.

| Launch → capture and destination | Checks per corner | Slow (ns) | Typical (ns) | Fast (ns) |
|---|---:|---:|---:|---:|
| Rising → rising, core and other ports | 2,298 | 2.584423 | 6.842980 | 8.979079 |
| Rising → rising, shared output ports | 8 | 2.741068 | 6.561677 | 8.772551 |
| Rising → falling, SNI registers | 4 | 0.768551 | 2.634312 | 3.394471 |
| Falling → rising, shared output ports | 8 | 0.861458 | 2.261321 | 3.065616 |
| Falling → rising, interface registers | 2 | 3.613122 | 5.247441 | 6.192191 |
| Falling → falling, SNI registers | 4 | 14.737268 | 15.369898 | 15.718909 |

These are minima for each group. The 2,324 checks per corner cover 2,310
distinct endpoints. Some endpoints have multiple possible launch edges.
The routed netlist, nominal SPEF and GDS match the packaged files by SHA-256.

## Full-cycle shortfalls before repair

The three full-cycle outputs below miss the older global setup margins.
All three share the Ethernet transmit path on lane 1. The separate hold,
clock-enable and cross-channel FIFO checks pass. No margin has been
subtracted from the output delay or added to the clock period.

| Rising launch | Typical slack (ns) | Shortfall (ns) | Fast slack (ns) | Shortfall (ns) |
|---|---:|---:|---:|---:|
| `uio_out[5]` | 6.561677 | 0.246529 | 8.772551 | 0.165168 |
| `uio_out[6]` | 6.632597 | 0.175609 | 8.830798 | 0.106921 |
| `uio_oe[6]` | 6.667362 | 0.140844 | 8.852886 | 0.084833 |

## Reproduce

Run `make test-route-plan` after `make setup-asic` to inspect the actual
LibreLane steps without running the router. `make harden` runs this check
automatically. The [routing plugin](../librelane_plugin_hold.py) and
[configuration](../src/config.json) reproduce the sequence used for the
repair. A single 64-iteration pass from global routing produced a different
route and exhausted the six-hour hosted build limit during clock repair.

| Detailed routing pass | Optimization limit | Antenna repair limit |
|---|---:|---:|
| First pass, save the pre-antenna database | 12 | 0 |
| Resume from that database | 4 | 3 |
| Reroute after hold pruning | 5 | 3 |
| Reroute after clock trimming | 10 | 3 |
| Reroute the active core | 64 | 3 |
| Reroute the hold and output driver repairs | 64 | 3 |

The local build and [shuttle workflow](../.github/workflows/gds.yaml)
pin LibreLane 3.1.0 and router seed 42. The first pass hands only its
OpenDB database to the next pass. LibreLane 3.1.0 normally performs
antenna repair in a separate step after detailed routing. Deferring all
antenna work until the clocks were locked caused OpenROAD to fail
while accounting for the fixed `clk_regs` net.

The [routing script](../scripts/route_repair.tcl) checks antennas after
each pass starting at the resume, repairs violations and reroutes the
affected nets in the same OpenROAD session. The [clock protection
script](../scripts/route_pruned.tcl) registers fixed clocks with the
global router only while it accounts for antenna repair. The independent
final antenna check still runs after routing. Signoff requires zero
routing violations, antenna violations and LVS errors.

The clean 3.1.0 build inserted 17 diodes at the resume and two after
pruning. Each repair finished with zero antenna violations. The final
netlists, DEF, LEF and timing results matched the verified route byte
for byte. The GDS SHA-256 was
`e9a648432cc23b168df4cbd16e503f0feb2fb4871d875813130996595fa3909c`.
Only timestamps differed in GDS, SDF and SPEF. KLayout confirmed zero
polygon differences on all 28 layers and identical label and placement
transforms. Netgen matched the circuits uniquely and Tiny Tapeout precheck
passed all 10 checks, including SG13CMOS5L DRC.

An earlier clean build from RTL with LibreLane 3.1.0rc1 reproduced
the initial routing database, final DEF, LEF, gate netlists, setup CSV
and complete `make check-layout` output byte for byte. The nominal SPEF
and all three corner SDFs differed only in their date fields. The rebuilt
GDS SHA-256 was
`2a991d57025394f1a3d814a22480a5e767ad19b01cea36d824495e2b0a562530`.
Only the library and structure timestamps changed. KLayout found zero
polygon differences on all 28 layers, with matching labels and instance
transforms. Netgen matched the circuits uniquely. Tiny Tapeout precheck
passed all 10 checks on the clean build, including SG13CMOS5L DRC.

Run `make setup-report RUN=runs/wokwi` after hardening, substituting the
route directory if needed. It writes three OpenSTA reports and `setup.csv`
under the route's `setup-checks/` directory. The [replay](../scripts/setup_paths.py)
checks the resolved SDC commands against the original Revision 6 constraints,
enumerates expected data, memory, clock-enable and output endpoints from the
netlist, and compares the overall setup and hold slacks with the metrics.
Incomplete coverage, STA warnings and inconsistencies cause a failure.
The [tests](../test/test_setup_paths.py) include truncated reports, duplicate
pins, changed constraints, missing paths and stale metrics. They also
check every group at its exact floor and with a 1 ps shortfall.

The report is diagnostic. Run `make check-layout RUN=runs/wokwi` for both
the layout and clock checks. The command reports both results even if one
fails. Either failure still blocks packaging. Use `make precheck` on
the corresponding packaged layout.

To repeat the stress sweep in WSL after hardening, run

```sh
for jitter in 0 125; do
    python scripts/sni_core_sta.py --route runs/wokwi --duties {45..55} \
        --extra-jitter-ps "$jitter"
done
```

Each invocation exits nonzero if any sampled waveform fails. Compare
the individual corner, duty and phase results with the CSV.
