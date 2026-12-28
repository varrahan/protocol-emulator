# Power-grid checks and Ethernet timing

The [fresh GDS build](sni-gds.md) repeats these checks from RTL and
adds full GDS design-rule checks and two LVS comparisons.

The completed tile has **zero disconnected-grid markers** on VPWR and
VGND. The 424 markers came from an intermediate layout, before the SRAM
supply stripes were in place. The fix changes when the flow verifies and
reports connectivity. The [hold-repaired route](sni-hold.md) already
contained the required metal.

## Where the markers came from

LibreLane's `OpenROAD.GeneratePDN` checks the initial grid while the
Metal4 stripes still stop at the four SRAMs. A fresh run reproduced
the same two marker files. The counts include a marker for each SRAM
on each rail.

| Rail | Disconnected shapes | Instance markers | After extension | After routing and fill |
| --- | ---: | ---: | ---: | ---: |
| VPWR | 272 | 4 | 0 | 0 |
| VGND | 144 | 4 | 0 | 0 |

The existing [stripe step](../odb_stripes.py) adds 74 full-height
stripes per rail over the SRAM pin columns. All 78 VPWR and 75 VGND
Metal4 stripe records after extension matched the routed DEF. The
[flow](../src/config.json) now runs a read-only [OpenROAD check](../scripts/power_grid.tcl)
at that point and again on the routed, filled database. It checks
the external terminals, special wiring and all 12 SRAM supply pins.
Each bank must connect `VDD!` and `VDDARRAY!` to VPWR and `VSS!` to VGND.

The [plugin](../librelane_plugin_sram_pdn.py) retains the initial
counts under `project__pre_extension_grid_errors`. It updates the
standard power-grid metrics only after explicit confirmation for
both nets. LibreLane's `ERROR_ON_PDN_VIOLATIONS` is enabled. The
[layout check](../scripts/check_layout.py) also requires both sets of
connectivity reports and independent confirmation in the IR report.
Feeding the checker the unextended layout failed on both rails and
reproduced all 424 markers byte for byte.

## Post-route checks

A fresh run through `Checker.PowerGridViolations` verified the early
flow. For the post-route measurements we resumed from the filled
`runs/sni-tx-hold` checkpoint, extracted parasitics again and generated
new timing reports and SDF models in the `sni-grid` run. The routed
ODB, DEF, functional netlist and powered netlist remained byte-identical.
The nominal SPEF changed only in its date field.

| Logic corner | Worst VPWR drop | Worst VGND rise | Worst setup | Worst hold |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 0.145 mV | 0.162 mV | +142.116 ps | +149.007 ps |
| Typical, 1.20 V, 25 °C | 0.165 mV | 0.184 mV | +1,391.479 ps | +275.129 ps |
| Fast, 1.32 V, −40 °C | 0.188 mV | 0.209 mV | +2,101.247 ps | +117.209 ps |

OpenROAD's static IR analysis confirmed both rails and produced finite
voltages for all four memories at each corner. The estimates use the
default tile supply-source model because package source locations are
unavailable. They exclude package impedance and transient switching
droop. Timing uses nominal extracted RC and the characterized corner
voltages. The fast SRAM library uses −55 °C. This check did not repeat
GDS generation, full-chip DRC or LVS.

All 99 OpenSTA checks at 60 MHz matched the previous route with zero
setup or hold violations. Each covered 2,298 endpoints. At every integer
duty from 45% through 55%, each corner used the nominal waveform and
two stressed waveforms shortening the high and low phases separately.
Independent ±125 ps edge offsets can shorten a phase by 250 ps. The
shortest phase was 7.2497 ns and the shortest period was 16.416 ns.
The existing 250 ps clock uncertainty remained in place. The smallest
hold slack clears the project's 110 ps target by 7.209 ps.

## Ethernet data and CRC

All **2,346 exchanges** passed on the regenerated SDF-derived models.
The Rust-built `sni_match` and `sni_reply` images matched the golden
binaries. Each of the 2,280 valid requests produced a complete 576-bit
PONG, including Ethernet CRC-32 bytes `2b 17 04 62` in wire order.
The checker compared the reply against RTL and an independent CRC
calculation at both the 24.7 ns PHY setup deadline and the sampling
edge. It detected no late or stale samples. All 33 bad-FCS frames and
33 unrelated DROP requests stayed silent.

| Corner | Correct PONGs | Correct rejections | Extra PHY margin with skew | Extra margin at exactly 10 ns |
| --- | ---: | ---: | ---: | ---: |
| Slow | 760 | 22 | +1.689128 ns | +5.689128 ns |
| Typical | 760 | 22 | +1.969293 ns | +5.969293 ns |
| Fast | 760 | 22 | +2.122149 ns | +6.122149 ns |

The 2,106 phase cases exercised both 45% and 55% duty with ±125 ps
core edge jitter. RX and TX clocks used independent phases, ±8 ns
external edge jitter, four fixed ±100 ppm frequency combinations and
two opposing drift ramps. Each pad and mux path took 5 ns ±2 ns,
allowing a 14 ns TX loop. Another 108 cases used complementary skew
to keep that loop at 10 ns. The remaining 132 cases targeted payload
and CRC transitions for both loop lengths at every integer duty from
45% through 55%.

All 2,346 case records and all 207 raw clock, pin and edge traces
matched the prior route, including three probe runs. All 24 standalone
reset replays and eight separate RTL and gate regression runs passed.
See the [per-corner results](sni-grid.csv). The pad delays are estimates.
Digital simulation does not establish analog pad behavior or
metastability tolerance.

## Reproduction

Use `make test-tools` for the report checks and `make harden` for a
new complete build. The following commands use the project environment
and the local extracted route and SDF-derived models. The first two
cover all 99 timing points. The third runs the shorter paired RTL and
gate regression at the two duty extremes.

```sh
python3 scripts/sni_core_sta.py --duties 45 46 47 48 49 50 51 52 53 54 55
python3 scripts/sni_core_sta.py --duties 45 46 47 48 49 50 51 52 53 54 55 --extra-jitter-ps 125
make -C test -f sni_core.mk SNI_CORE_MODELS="rtl slow typ fast" SNI_CORE_POINTS="45/125 55/125"
```

The timing script accepts `--route runs/wokwi` for a fresh full build.
The local verification records, full sweep scripts and replay inputs
are under `test/output/sni-grid`. To check an individual slow-corner
FCS transition there, run `python3 replay_core.py slow focus0 1`.
