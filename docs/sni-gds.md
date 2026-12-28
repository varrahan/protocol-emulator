# Fresh GDS build and Ethernet verification

The 8 × 4 IHP tile passed the full SG13CMOS5L design-rule check and
both layout-versus-schematic comparisons. The completed power grid has
zero disconnected shapes or instances on either rail.

The build in `runs/sni-gds` started from RTL with LibreLane 3.1.0rc1
and IHP PDK revision `e73adb4045731ddec21634146d536380057f6a26`.
It ran synthesis, placement, clock tree synthesis, routing, hold repairs,
fill insertion, extraction and GDS generation in a separate directory.
The final DEF, OpenDB database, gate netlist and powered netlist match
the [previous route](sni-grid.md) byte for byte. The nominal SPEF differs
only in its timestamp.

## GDS and physical checks

The packaged GDS is `tt_um_varrahan_protocol_emulator.gds`. Its SHA-256
digest is `eed8ebf3bdc103e40db97683b304f2aea934dca318665c4d673dd43f808dd965`.
The physical audit verified that this file matches the build output
and the input to the direct GDS extraction.

| Check | Result |
| --- | --- |
| Tiny Tapeout precheck | All 10 tests passed |
| KLayout SG13CMOS5L DRC | 0 markers across 332 report categories |
| Pin labels and zero-area checks | 0 markers |
| Routing DRC, antenna and disconnected pins | 0 violations |
| GDS vs. DEF | All 87,869 component placements and 181,829 via locations matched |
| GDS vs. PDK | All 54 cell designs matched, including the SRAM used in four banks |
| Netgen LVS from DEF and LEF | Unique match, 0 errors |
| Netgen LVS from GDS | Unique match, 0 errors |

The KLayout check ran on the actual packaged GDS using the IHP deck.
LibreLane's internal DRC summary says `N/A` because the project runs
this deck separately through Tiny Tapeout. Both Netgen comparisons used
the same powered netlist. The SRAMs are black boxes for LVS. Their
library geometry, instance locations and external connections were
checked separately.

**Magic extraction diagnostics.** The standard extraction reported
zero illegal overlaps. The additional GDS extraction reported 30
overlaps in SRAM cells and six terminal warnings in decoupling cells.
To isolate their source, a control layout contained only one unmodified
PDK SRAM and one each of the two affected PDK decoupling cells. It had
no project wiring. Magic reproduced all 36 messages at exactly the
same coordinates. No extra markers appeared in the tile. The raw
diagnostics remain in the evidence.

## Power grid and timing

Both OpenROAD continuity checks passed, first after the SRAM supply
stripes were extended and again after routing and fill. All 153 Metal4
stripes agreed between the two stages. The 276 VPWR and 148 VGND
[initial markers](sni-grid.md#where-the-markers-came-from) remain in
the pre-extension diagnostic counts. All three IR runs checked the
final layout, including the 12 SRAM supply connections.

| Logic corner | VPWR drop | VGND rise | Worst setup | Worst hold |
| --- | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 0.145 mV | 0.162 mV | +142.116 ps | +149.007 ps |
| Typical, 1.20 V, 25 °C | 0.165 mV | 0.184 mV | +1,391.479 ps | +275.129 ps |
| Fast, 1.32 V, −40 °C | 0.188 mV | 0.209 mV | +2,101.247 ps | +117.209 ps |

The table gives the worst static voltage changes under OpenROAD's
default tile supply-source model. The project has no package supply
location file. Package impedance and transient voltage droop are
outside this model. Timing uses nominal extracted RC and characterized
corner voltages. The fast SRAM library uses −55 °C.

All 99 OpenSTA checks passed at 60 MHz, with no setup, hold or
pulse-width violations. Each checked 2,298 endpoints including 39 clock
gates and 296 SRAM inputs. At each integer duty from 45% through 55%,
the three waveforms per corner included nominal timing, a shortened
high phase and a shortened low phase. Independent ±125 ps edge jitter
can shorten a phase by 250 ps. The shortest phase was 7.2497 ns and the
shortest period was 16.416 ns. The existing 250 ps uncertainty remained
in place. The minimum hold slack clears the 110 ps target by 7.209 ps.

## Ethernet data and CRC

All **2,346 exchanges passed**. Each of the 2,280 valid PING requests
returned the expected 576-bit PONG. The Ethernet CRC-32 bytes were
`2b 17 04 62` in wire order. The checker decoded the reply both 24.7 ns
before the PHY sampling edge and at the edge. It compared the payload
and FCS with the fresh RTL captures and an independent CRC calculation.
All 33 corrupt frames and 33 unrelated DROP frames stayed silent. The
audit found zero late or stale samples.

| Corner | Correct replies | Correct rejections | Minimum PHY margin with skew | Minimum margin at exactly 10 ns |
| --- | ---: | ---: | ---: | ---: |
| Slow | 760 | 22 | +1.689128 ns | +5.689128 ns |
| Typical | 760 | 22 | +1.969293 ns | +5.969293 ns |
| Fast | 760 | 22 | +2.122149 ns | +6.122149 ns |

The [corner results](sni-gds.csv) give the minimum margins above the
24.7 ns requirement. The main sweep used 2,106 RX and TX phase cases at
45% and 55% core duty. It included ±125 ps core jitter, ±8 ns external
edge jitter, four fixed ±100 ppm frequency combinations and two opposing
drift ramps. The pad and mux model allowed 5 ns ±2 ns on each path, for
up to 14 ns on the TX loop. Another 108 cases used complementary skew
to keep the loop at 10 ns. The remaining 132 cases targeted payload and
FCS transitions over both loop lengths at every integer duty from 45%
to 55%. The digital model does not establish metastability tolerance
or actual board and pad behavior.

The Rust-built `sni_match` and `sni_reply` programs ran together.
All 23 program binaries matched their golden files. The tests regenerated
810 RTL reference cases and three SDF-derived gate models from the
new run. All 24 reset replays and eight separate RTL and gate regressions
passed. Every case record and all 207 timed clock, edge and pin traces
matched the previous grid-checked route.

## Local evidence

The package, reports, run scripts and replay inputs are in
`test/output/sni-gds`. The [physical flow](../src/config.json) uses the
same project configuration as `make harden`. The isolated run preserves
the original `runs/wokwi` directory. The following commands use the
freshly extracted design and the SDF models retained with this run.

```sh
. .venv/bin/activate
python test/output/sni-gds/signoff.py
python scripts/sni_core_sta.py --route runs/sni-gds --duties 45 55 --extra-jitter-ps 125
make -C test -f sni_core.mk SNI_SDF_DIR="$PWD/test/output/sni-gds/sdf" \
    SNI_BUILD_ROOT=sim_build/sni-gds SNI_CORE_MODELS="rtl slow typ fast" \
    SNI_CORE_POINTS="45/125 55/125"
```

The last two commands run the shorter checks at the two duty extremes.
Use the scripts and manifests listed in the local verification directory
for the full sweep.
