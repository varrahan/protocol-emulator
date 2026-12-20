# IHP physical design for revision 3

The 8 × 4 tile outline is 1724.16 × 710.64 µm. This is a local WSL
build for `ttihp27a` on `ihp-sg13cmos5l` using LibreLane 3.1.0rc1.
The clock period is 16.666 ns, rounded down to the nearest picosecond
for 60 MHz. See the [power comparison](power.md) and
[programming reference](architecture.md).

## Post-route timing

Each slack is the worst in its column in ns. The last two columns are
the minima over the twelve integrated clock-gate enable inputs.

| Corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Fast, 1.32 V | +10.0641 | +0.1366 | +10.0641 | +0.4572 |
| Typical, 1.20 V | +8.0095 | +0.3306 | +8.3709 | +0.8156 |
| Slow, 1.08 V | +2.7357 | +0.6686 | +4.2764 | +1.4566 |

These are all three configured corners for the nominal 1.20 V part. The
fast standard cells use −40 °C and the matching fast SRAM view is −55 °C.
The other pairs are both 25 °C and both 125 °C. OpenRCX provides one
nominal extraction rule set for this flow, so the same nominal SPEF is
used at all three corners. [Signoff](../src/signoff.sdc) uses the original
LibreLane constraints, including 0.25 ns uncertainty, early and late
derates of 0.95/1.05 and 20% of the period for I/O delays. The extra
0.55 ns transition target in [pnr.sdc](../src/pnr.sdc) applies during
implementation. Silicon, asynchronous metastability, pads, board loads
and the complete external buses still require hardware evaluation.

The limiting slow setup path runs from channel 0 SRAM output bit 55 to
bit 0 of the phase counter (`sequencer.elapsed`). The fast hold path runs
from `pin_meta[2]` to `pin_sync[2]`. The tool estimates 71.79 MHz for
the limiting setup path. The supported target remains 60 MHz.

| Layout | Core utilization | Worst setup | Worst hold |
| --- | ---: | ---: | ---: |
| Previous revision 3, eight gates | 30.2547% | +2.2052 ns | +0.1330 ns |
| First trial, execution and timing gates added | 30.4989% | +2.0089 ns | +0.1352 ns |
| Final, FIFO control and loader state also gated | 30.4512% | +2.7357 ns | +0.1366 ns |

The programming interface is unchanged. During a side-by-side RTL run,
the previous and current implementations produced identical host
responses, output data and output enables on 195,666 rising edges across
26 tests. The testbench starts low so that each clock gate samples reset
before the first active edge. The simulation covers these inputs only.

### Integrated clocks

Host command decoding and input synchronization use the external
clock. Each channel has six IHP `sg13cmos5l_lgcp_1` cells for the loader,
two FIFO arrays, shared context, execution and timing banks. The execution
clock also serves FIFO control. The clock tree retains the 75 µm buffer spacing of the eight-gate layout.
[Clock behavior](architecture.md#execution-clock-gating) describes how
events and pin transitions wake the banks.

The timing summary can truncate its path list at 1,000 endpoints.
[scripts/check_clocks.py](../scripts/check_clocks.py) reopens the final
netlist, matching Liberty pair, corner SDC and extracted SPEF. It requires
both min and max paths to every identified integrated clock gate and
rejects pulse-width, minimum-period or enable violations. See
`runs/wokwi/clock-checks/*.rpt`. Sequential data paths that cross between
the parent clock and gated branches remain timed normally.

| Final report metric | Value |
| --- | ---: |
| Core area | 1,208,170 µm² |
| Two SRAMs | 186,361 µm² |
| Standard cells before fill | 181,542 µm² |
| Instance utilization including macros | 30.45% |
| Sequential standard cells | 987 |
| Routed wire length | 500.5 mm |
| Setup, hold, fanout, max slew and max capacitance violations | 0 |
| Detailed routing errors, antenna violations and illegal overlaps | 0 |
| Netgen LVS errors | 0 |
| Tiny Tapeout precheck, including SG13CMOS5L KLayout DRC | 10/10 passed |

The table uses `design__instance__utilization`. The TT summary has a
separate logic utilization statistic. Wire length and clock skew constrain
the design even with substantial free area. The original [tile study](expansion.md)
and [hardware study](hardware-study.md) predate this integration.

## SRAM integration

The two 256 × 64 instances use the unmodified IHP GDS and Liberty views.
Their origins are (48.32, 3.78) and (902.56, 3.78) µm with FS orientation.
The [configuration](../src/config.json), [power grid](../src/pdn_cfg.tcl),
[plugin](../librelane_plugin_sram_pdn.py), [stripe script](../odb_stripes.py)
and [black-box declaration](../src/sram_bb.v) follow the
[Tiny Tapeout SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db),
which credits Ken Pettit's power integration work. IHP's Apache-2.0 functional
models in [the testbench](../test/sram_model) and the source abstract come from
PDK revision `e73adb4045731ddec21634146d536380057f6a26`.

The SRAM has separate VDD! and VDDARRAY! pins. Both connect to VPWR.
In the original LEF, Metal4 routing obstructions span the empty gaps between
these pins. OpenROAD reported shorts where vertical VPWR stripes crossed
these obstructions. The [abstract generator](../scripts/sram_lef.py) verifies
the original LEF checksum and uses KLayout to inspect layer 50/0 of the
unmodified SRAM GDS. It removes the 64 crossbars from the local LEF only
where the remaining side obstructions leave an empty gap. It retains both
supply pins and the ground pins unchanged. This view is specific to the
common supply. Run `.venv/bin/python scripts/sram_lef.py --check` to verify
the checked-in view, or omit `--check` to regenerate it.

## Verification sequence

1. `make harden` checks the local LEF and builds the layout. Initial PDN
   generation reports 404 connectivity violations before the custom step
   spans the memories. The step adds 35 VPWR and 35 VGND stripes over each
   memory. The final IR report confirms all shapes on both nets connected.
   The intermediate violation count remains in the aggregate metrics.
2. `make check-layout`, also run by `make harden`, enforces final connectivity,
   two macro instances, zero LVS errors, routing and antenna checks, no
   illegal overlaps, and a post-route clock and timing check for every corner.
   It rejects missing corners, negative slack, slew, capacitance or fanout
   errors and residual unannotated nets after LibreLane filtering. In this
   run the only filtered drivers were 65 clock-tree load outputs. These
   checks compensate for the intermediate PDN and overlap error switches
   in the SRAM example. Netgen verifies the
   connections to the memory macros, treating their internals as black boxes.
3. `make precheck` checks the packaged GDS with the Tiny Tapeout precheck,
   including the IHP KLayout design rules. The SRAM example disables Magic
   DRC because of internal macro markers. The template also disables the
   separate LibreLane KLayout DRC step. Consequently the manufacturability
   summary says DRC is unavailable. Check the separate precheck report.
4. `make test-gl` simulates the packaged netlist using the IHP cell models
   and the same pin-level tests used on RTL. See [test notes](../test/README.md).

Local outputs are ignored by Git. The main reports are
`runs/wokwi/*-openroad-stapostpnr/summary.rpt`,
`runs/wokwi/*-openroad-irdropreport/irdrop.rpt`,
`runs/wokwi/*-netgen-lvs/reports/lvs.netgen.rpt`,
`tt_submission/stats/metrics.csv` and `tt/precheck/reports/results.md`.
