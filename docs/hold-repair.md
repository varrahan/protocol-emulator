# Why revision 4 uses 3,058 hold repair cells

This study covers the earlier layout. See [selective clock trimming results](clock-trim.md) for the new build.

The [verified 60 MHz layout](clock-skew.md) spends **1,707 cells (55.8%)**
on paths that return to the launching register. Another **797 (26.1%)** sit
on paths between different registers behind the same clock gate. Together
these account for **81.9%** of the repairs. These are same-edge timing
checks. A longer clock period does not give data more time on a hold check.

## Where the cells went

Each row counts physical cells, assigning each one to its tightest hold
path over all three extracted corners. A shared repair can protect many
paths. A path can traverse multiple repair cells. The 3,058 assignments
cover 2,000 distinct destination pins. All cells were most constrained
at the fast corner, although the limiting path sometimes changed by corner.

| Limiting path | After CTS | After global routing | Local | Total | Share |
| --- | ---: | ---: | ---: | ---: | ---: |
| Register back to its own D input | 1,535 | 172 | 0 | 1,707 | 55.8% |
| Other register on the same gated branch | 441 | 356 | 0 | 797 | 26.1% |
| SRAM input | 335 | 17 | 0 | 352 | 11.5% |
| Register on another branch of the same clock | 83 | 117 | 1 | 201 | 6.6% |
| Clock gate enable | 0 | 1 | 0 | 1 | <0.1% |
| **Total** | **2,394** | **663** | **1** | **3,058** | **100%** |

The branch is the last integrated clock gate on the reported clock path,
or the always-on tree if there is none. The local repair is the input
to `lane0.half_tx`. All 3,058 instances are `sg13cmos5l_dlygate4sd3_1`.
At 4.32 × 3.78 µm per cell they occupy about 49,936 µm², or 4.13% of the
core footprint before accounting for wires or physical fill.

### What to target

Both lanes are combined. These counts are alternative views of the table
above, so overlapping groups should not be added together.

| Capture group | Cells | What drives the count |
| --- | ---: | --- |
| Direct packet gate branches | 1,334 | 851 feedback paths, 456 other same-branch paths, 27 incoming paths. The CRC field alone accounts for 148 cells |
| TX and RX FIFO backing storage | 336 | 168 each. Feedback accounts for 294 cells, including 262 with a single mux as the only logic |
| Polynomial, CRC seed, XOR mask and residue | 266 | 252 feedback cells. These infrequently written registers hold their values while other packet state updates |
| Loader partial word | 112 | Short shift paths between neighboring register bits |
| SRAM write data | 291 | The largest subset of the 352 SRAM repairs. Address inputs account for another 34 and bit masks for 19 |

### Why balancing alone has limited effect

In the [FIFO](../src/protocol_channel.v), `store_gate` clocks all 64 backing
flops on a ring write. Only the addressed byte changes, so other words
retain data via feedback. One example is `lane1.txq.data[0][3]`, implemented
by `_33181_`. The launch and capture clock paths are identical and the
residual skew after common-path correction is zero.

| Fast-corner contribution | Time |
| --- | ---: |
| Clock to Q | 112.2 ps |
| Feedback mux and wiring | 67.6 ps |
| Earliest data without the delay-cell arc | 179.7 ps |
| Required hold time including 250 ps uncertainty and −19.8 ps library hold | 230.2 ps |
| Slack without the arc | −50.5 ps |
| Delay added by `hold4917` | 239.5 ps |
| Extracted hold slack | +189.0 ps |

Moving a clock edge moves both ends of this loop together. The positive
slack reflects the size of the available delay step. Removing that step
would consume more than the available margin. Across all feedback rows,
the median residual skew was zero and the median slack after subtracting
all hold-cell arcs on that path was −38.9 ps.

### Where a missing repair hurts most

For a diagnostic only, OpenSTA set the A→X cell delays of the 3,058
repairs to zero with an SDF overlay. Existing wire parasitics, cell loads,
clock uncertainty and derates remained in place. The tool then selected
the worst failing min path per endpoint. This approximates the loss of
the delay arcs on fixed wiring. Only rerouting and extraction can measure
a physical removal.

| Corner | Failing endpoints | Feedback | Other same branch | SRAM | Between branches | Worst hold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fast | 1,777 | 1,104 | 243 | 260 | 170 | −458 ps |
| Typical | 408 | 0 | 63 | 232 | 113 | −586 ps |
| Slow | 244 | 0 | 2 | 215 | 27 | −817 ps |

SRAM inputs account for 108.94 ns of the 111.56 ns of total negative hold
slack in the slow diagnostic. Their median fast library hold requirement
is about +382 ps versus −18 ps for feedback paths. Several stages on a
write path can therefore be necessary even with well-balanced clocks.

## Private removal experiment

The experiment used the same placement, CTS, post-route constraints and
19 clock gates as the active design. It left the RTL and active submission
unchanged.

1. Subtract each cell's own delay from its controlling min-path slack
   separately in every corner. Require at least 110 ps of estimated residual
   margin in all three. This is a screening threshold, not a signoff change.
2. Restrict the pool to short, single-output-load connections with at most six
   loads on the incoming net. Limit the distance from the delay cell to its
   sink to 35 µm Manhattan. Exclude SRAM and gate-enable limiting paths,
   direct SRAM and gate loads, antenna diode loads and the local repair.
3. Zero all 554 selected delay arcs together. This produced 53 failing
   endpoints at fast (−118.2 ps worst) and two at typical (−50.8 ps).
   Shared paths invalidate independent subtraction. Retain only cells
   whose output pin still had at least 110 ps of min slack in every corner
   with the entire pool bypassed.
4. Repeat the screen for the resulting **332 cells**. It preserved the
   original worst hold slack in every corner. The selection consists of
   138 feedback, 125 same-branch and 69 cross-branch repairs. Of these,
   146 came from CTS and 186 from global routing. The direct packet and
   execution branches contributed 157 and 73 respectively.
5. On a private copy of the post-global-route timing checkpoint, reconnect
   loads, remove the 332 instances, legalize placement, update global routing
   and guides, then run detailed routing, extraction and all three STA cases.

The private route removed **332 cells (10.9%)** and met 60 MHz with the
same resolved timing constraints. It leaves less fast-corner hold margin.
The active build and Tiny Tapeout submission still use 3,058 cells.

| Corner | Active setup | Trial setup | Active hold | Trial hold |
| --- | ---: | ---: | ---: | ---: |
| Slow | +1.0325 ns | +1.4058 ns | +0.3692 ns | +0.3526 ns |
| Typical | +6.4809 ns | +6.5992 ns | +0.2536 ns | +0.1975 ns |
| Fast | +8.7539 ns | +8.8202 ns | +0.0885 ns | +0.0273 ns |

| Metric | Active | Trial |
| --- | ---: | ---: |
| Hold repair cells | 3,058 | 2,726 |
| Clock buffers | 739 | 739 |
| Total timing repair buffers | 5,540 | 5,208 |
| Core utilization | 41.36% | 40.91% |
| Routed wirelength | 985.786 mm | 984.541 mm |
| Vias | 146,734 | 145,763 |

All 19 clock gates passed setup and hold checks at each corner. The trial
had zero setup, hold, slew, capacitance, fanout, routing DRC or antenna
violations. All 45 functional tests passed on the routed gate netlist.
The trial stopped before GDS packaging, LVS and Tiny Tapeout precheck.
Only the active build has passed those checks. The saved cell list is specific to this netlist and placement.

### Why the hold margin moved

The active design's tightest hold path, from `lane0.stream.total[7]` to
`lane0.packet_size[10]`, contains no hold repair cell. Its slack only
changed from +88.5 to +86.4 ps. The trial's new limiting paths all run
from `host_sync[1]` to bit 5 of lane 0 TX FIFO words 0 through 3.

The worst of the four, word 3, kept `hold5714` on its incoming path.
Its slack fell from +104.8 to +27.3 ps. The data arrived 3.6 ps earlier
while the capture clock arrived 73.9 ps later. The two input branch drivers stayed
in place and both layouts used three clock input diodes. The primary
clock net length rose from 1,025 to 1,191 µm and its via count from 34
to 66. The fast late arrival at the ×8 root output rose by 76.9 ps.
The always-on host branch bypasses that root.

For the next experiment, preserve or guide the primary clock route before
retrying this pruning pass. Check the four FIFO paths and all other
corners after extraction. The 110 ps screening threshold applied only
to selected repair pins and cannot protect unrelated paths against
rerouting. If necessary, retain local padding on the four FIFO paths.

## Further options

* Prioritize repairs that also sit on a slow setup path. For instance,
  `hold7574` protects a short lane 0 sequencer path and also costs 691 ps
  on the original slow-corner setup path from the SRAM to the execution
  clock gate. It passed the joint screen. A new critical path can take
  over, so the recovered setup margin need not equal the cell delay.
* For a future RTL experiment, try a decoded word enable for each FIFO
  backing byte using integrated clock gates. That changes four storage
  gates into 32. Preserve the bypass and simultaneous push/pop behavior,
  then check the write decoder's gate setup and hold time, clock power,
  and every new data path. The 294 feedback rows are an upper bound
  on the population this targets.
* Separately test clock enables for the four 32-bit packet configuration
  registers per lane in [packet_engine.v](../src/packet_engine.v).
  Preserve reset and command priority. These registers are a better
  first target than a frequently shifting CRC accumulator.
* Keep the SRAM padding and 250 ps signoff uncertainty intact. Consider
  smaller delay cells for area where a delay is still required. Both
  smaller variants occupy 14.52 µm² versus 16.33 µm² on the current LEF.
  Such a substitution saves area but does not reduce instance count.

## Reproducing the inventory

Run `make hold-report` from the project root in the WSL environment after
hardening. The [report script](../scripts/hold_report.py) reads the CTS
and global-route timing checkpoints, routed netlist, resolved SDCs,
libraries and extracted nominal SPEF. The [OpenSTA probe](../scripts/hold_paths.tcl)
runs a min-path check through each repair output. The script checks the
corner slack against the original run and requires full cell coverage.
It writes the per-corner reports and `test/output/holds/hold_cells.csv`.
The target does not modify the layout or replay the removal experiment.
The local trial list in `test/output/holds/trial_removals.csv` records the
original controlling paths and estimated bypass slacks at the selected
pins. The trial's actual extracted results are in
`.tools/holds/candidate/run/final/metrics.csv`.

All timing here uses the available logic corners (1.08 V at 125 °C,
1.20 V at 25 °C, 1.32 V at −40 °C) and the corresponding SRAM libraries
including the −55 °C fast SRAM. Only the nominal RC extraction is covered.
