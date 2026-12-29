# IHP physical design

## Revision 6

The wait grant is the only register clocked directly by the core gate.
The interface gate owns 25 registers, including the two four-bit wake
masks. Both input synchronizers remain on the primary clock. The clock
planner checks the new balancing chains before removing serial stages,
and the layout checker reconstructs the clock connections after routing.
The wait register shares an existing gated clock branch. After clock
trimming, the flow removes its private delay chain, shortens the two
packet branches, reroutes the affected nets and re-extracts delays
before hold repair. The [revised power and timing report](revision6-active.md)
compares the result with both Revision 5 layouts and the first Revision 6
build. The [output driver repair and timing audit](revision6-setup.md)
cover the subsequent reroute and distinguish both launch edges at the
shared output pins. Use a 50% duty cycle for the quoted 60 MHz margins.

## Combined revision 5 design

The active 6 × 4 configuration keeps the revision 5 FIFO routes, four
SRAM banks, clock gates and reset tie sharing. It adds the falling-edge
SNI outputs and checks both rails after stripe extension and final routing.
The SNI clock taps are selected by register and packet gate. Timing reports
drive the data buffer and hold repair plans. Earlier netlists used specific
cell IDs, fixed placement sites and clock clusters for additional tuning.
Those steps are excluded from this build. The prior signoff limits still
apply. Run `make verify` and repeat the SNI timing sweep before using the
new layout for fabrication.

The [revision 5 measurements](revision5-margin.md) predate the SNI change.
The [SNI measurements](sni-gds.md) use the separate 8 × 4 build.

## Earlier builds

For the revision 4 layout, see [split SRAM results](sram-banks.md)
and [power-grid checks](sni-grid.md). The verification sequence and
marker counts below describe the earlier two-macro build.

## Revision 3

The 8 × 4 tile outline is 1724.16 × 710.64 µm. This local WSL build
targets `ttihp27a` on `ihp-sg13cmos5l` using LibreLane 3.1.0rc1.
The period is 16.666 ns, rounded down to the nearest picosecond for
60 MHz. See the [power comparison](power.md) and
[programming reference](architecture.md).

## Post-route timing

All three configured PVT corners pass. There are zero setup and hold
violations and zero total negative slack at each corner. All slacks
below are in ns. Gate values are minima over 15 integrated gates,
including the shared gate.

| Corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Fast, 1.32 V | +9.9491 | +0.0385 | +10.7609 | +0.3551 |
| Typical, 1.20 V | +7.3508 | +0.2505 | +7.9350 | +0.6797 |
| Slow, 1.08 V | +1.6786 | +0.5868 | +2.6400 | +1.2312 |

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

The worst slow setup path runs from `lane1.sram/A_DOUT[45]` to
`lane1.txq.wr[2]`. The limiting setup path gives a tool estimate
of 66.72 MHz. The verified target remains 60 MHz.

**The minimum hold slack is 38.5 ps.** The worst path starts at
`pin_sync[3]` and ends at `lane0.capture.prev[3]` on the shared clock.
The [initial trial](always-on.md) had three fast-corner hold violations,
with a worst slack of −75.5 ps. The
[configuration](../src/config.json) enables
`RUN_POST_GRT_RESIZER_TIMING` with a
`GRT_RESIZER_HOLD_SLACK_MARGIN` of 0.18 ns. The resizer added 127 hold buffers
after global routing. This margin guides repair. The final signoff
constraints are identical to those of the fourteen-gate tree.
Recheck all corners after any routing or clock-tree change.

| Layout | Core utilization | Worst setup | Worst hold |
| --- | ---: | ---: | ---: |
| Shared countdown and context, twelve gates | 30.4512% | +2.7357 ns | +0.1366 ns |
| Separate watchdog clocks, fourteen gates, original tree | 30.6312% | +2.3100 ns | +0.1391 ns |
| Same fourteen gates, ×2 tree with one ×8 input | 29.8868% | +2.3580 ns | +0.1110 ns |
| Shared parent gate and hold repair, fifteen gates | 29.9556% | +1.6786 ns | +0.0385 ns |

### Integrated clocks

The [clock tree study](clock-study.md) identified oversized drivers on
the ungated tree and the two SPI timing branches. [LibreLane](../src/config.json)
builds the tree with `sg13cmos5l_buf_2` for both the root and buffer list.
After CTS, [Project.SizeClockInput](../librelane_plugin_clock.py) runs
[clock_input.tcl](../scripts/clock_input.tcl) before timing repair.
It finds the main CTS buffer directly connected to the clock port and
replaces it with `sg13cmos5l_buf_8`, then legalizes placement and writes
the updated physical and Verilog views. The separate delay chain stays
at ×2. Setting the global root to ×8 would also enlarge gated branches.

The final netlist has one ×8 and 461 ×2 CTS and delay buffers. The
primary port drives two buffer inputs and three antenna diodes, five
loads against a limit of eight. The [layout check](../scripts/check_layout.py)
verifies the buffer strengths after routing. Buffer spacing is 75 µm.

Each channel has seven IHP `sg13cmos5l_lgcp_1` cells for the loader,
two FIFO arrays, shared context, execution, timing and watchdog.
The [shared gate](architecture.md#shared-clock-gate) supplies both
local trees, both SRAM clock ports, the previous pin samples and the
host response bank. The host bus and pin synchronizers remain on the
incoming clock.

| Corner | Shared gate setup | Shared gate hold | Worst watchdog setup | Worst watchdog hold |
| --- | ---: | ---: | ---: | ---: |
| Fast | +11.5736 | +2.1275 | +11.2600 | +0.3551 |
| Typical | +10.7016 | +3.4500 | +10.1090 | +0.6797 |
| Slow | +8.8096 | +5.8158 | +6.0667 | +1.2312 |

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
| Standard cells before fill | 175,554 µm² |
| Instance utilization including macros | 29.96% |
| Sequential standard cells | 987 |
| Routed wire length | 504.8 mm |
| Setup, hold, fanout, max slew and max capacitance violations | 0 |
| Detailed routing errors, antenna violations and illegal overlaps | 0 |
| Netgen LVS errors | 0 |
| Tiny Tapeout precheck, including SG13CMOS5L KLayout DRC | 10/10 passed |

The table uses `design__instance__utilization`. The TT summary has a
separate logic utilization statistic. Wire length and clock skew constrain
the design even with substantial free area. The original [tile study](expansion.md)
and [hardware study](hardware-study.md) predate this integration.

### Functional coverage

A side-by-side RTL regression ran the prior and current designs over
585,498 active comparison cycles in 35 tests. Host outputs, pin drives,
enables and both channels' PCs, counters, guard states, interrupt causes,
capture status, pulse widths, queue depths, markers, fault and done
flags matched at the sampled edges. These checks cover the inputs exercised by the
[RTL tests](../test/README.md).

The host and assembler suite passed 66 tests. All 32 functional tests
passed on both the synthesized netlist and the packaged routed netlist,
including a test for the first pin edge after START. Three additional
RTL tests count gated clock edges. A separate request-phase sweep
compared host and pin responses for all 128 command payloads at 32
offsets within the clock period. All 4,096 responses matched the
previous layout with the usual third-edge acknowledgment.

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
   The final model reports worst drops of 76.0 µV on VPWR and 95.1 µV
   on VGND. These are layout estimates for the modeled loads.
2. `make check-layout`, also run by `make harden`, enforces final connectivity,
   two macro instances, zero LVS errors, routing and antenna checks, no
   illegal overlaps, and a post-route clock and timing check for every corner.
   It rejects missing corners, negative slack, slew, capacitance or fanout
   errors and residual unannotated nets after LibreLane filtering. Each corner
   listed 61 driver exclusions. Checking the flat netlist confirmed 40
   clock-tree dummy outputs and 21 unloaded logic outputs. No loaded
   net remained unannotated. These checks compensate for the intermediate
   PDN and overlap error switches in the SRAM example. Netgen verifies the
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
