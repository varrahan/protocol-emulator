# Packet configuration clock gating and hold pruning at 60 MHz

**The revised design passes 60 MHz at all three configured PVT corners.**
The [previous design](fifo-single.md) used 2,729 hold cells. This layout
uses **2,443**, a reduction of 286 (10.5%). Feedback repairs fell by
352 (21.5%). At the typical corner, dual USB TX saves 0.947 mW and dual
Ethernet TX saves 0.922 mW. The other 13 workloads all cost slightly more.

The [clock buffer investigation](clock-buffers.md) traces the 72 additional
buffers and compares isolated changes to this layout. This 811-buffer layout
is the baseline for the [trimmed clock tree](clock-trim.md).

## Power across 15 workloads

Each cell gives the new estimated total power and the change from the
previous single-gate FIFO layout at the same corner. Reductions have
a minus sign. The [45-case CSV](packet-gates-power.csv) includes both
absolute values, pin coverage and the power breakdowns.

| Workload | Slow, mW | Typical, mW | Fast, mW |
| --- | ---: | ---: | ---: |
| Both stopped | 0.2005 (+0.92%) | 0.2598 (+1.10%) | 0.4305 (+1.01%) |
| TX wait | 0.4032 (+0.27%) | 0.5131 (+0.35%) | 0.7445 (+0.39%) |
| Pin guard | 0.3927 (+0.31%) | 0.4994 (+0.40%) | 0.7256 (+0.44%) |
| Capture | 0.8868 (+1.25%) | 1.1211 (+1.28%) | 1.4924 (+1.23%) |
| Deadline | 0.5316 (+0.82%) | 0.6727 (+0.90%) | 0.9406 (+0.89%) |
| Capture and deadline | 1.0274 (+1.39%) | 1.2961 (+1.43%) | 1.7095 (+1.38%) |
| PS/2 RX | 0.5203 (+0.79%) | 0.6582 (+0.87%) | 0.9224 (+0.85%) |
| Timed wait | 0.6847 (+1.24%) | 0.8670 (+1.31%) | 1.1810 (+1.29%) |
| UART TX | 0.6923 (+0.88%) | 0.8772 (+0.94%) | 1.1941 (+0.94%) |
| Pulse TX | 0.7179 (+0.76%) | 0.9084 (+0.81%) | 1.2328 (+0.82%) |
| SPI channel 0 | 0.6510 (+0.91%) | 0.8265 (+0.97%) | 1.1351 (+0.97%) |
| SPI channel 1 | 0.6520 (+0.04%) | 0.8264 (+0.07%) | 1.1349 (+0.11%) |
| Dual SPI | 0.9044 (+0.56%) | 1.1425 (+0.60%) | 1.5282 (+0.61%) |
| Dual USB data TX | 2.9147 (-20.51%) | 3.6582 (-20.57%) | 4.6346 (-20.09%) |
| Dual Ethernet TX | 2.9805 (-19.73%) | 3.7506 (-19.74%) | 4.7654 (-19.23%) |

The six packet cases save **19.98% on average**. The other 39 cases
increase by **0.82% on average**, ranging from +0.04% to +1.43%.
Averaging the 45 individual percentage changes gives **−1.95%**.
This statistic gives equal weight to a percentage change in stopped
power and one in packet power.

For an example of energy use, spending equal **time** in each of the
15 workloads at the typical corner reduces average power from
1.3102 to 1.1918 mW (−9.04%). The packet cases contribute more power
per unit time. In a two-workload mix of dual SPI and dual USB TX at the
typical corner, the 6.79 µW SPI increase balances the 947.17 µW USB
saving at about 0.71% of time spent transmitting USB. That example
excludes transitions between workloads.

### What changed at the typical corner

| Workload | Configuration bits before, µW | Configuration bits and eight gates after, µW | Change in CTS buffers and balancing delays, µW | Whole-chip change, µW |
| --- | ---: | ---: | ---: | ---: |
| TX wait | 0.629 | 0.642 | +1.073 | +1.796 |
| Dual SPI | 0.746 | 0.761 | +5.043 | +6.790 |
| Dual USB data TX | 804.994 | 7.876 | −159.332 | −947.166 |
| Dual Ethernet TX | 785.547 | 7.821 | −155.537 | −922.239 |

The clock gates keep the configuration words idle while the engine
streams packet data. During SPI the packet clock was already idle.
In the new layout the SPI workload spends an extra 16.20 µW on CTS
buffers and saves 11.16 µW on balancing delays. The configuration
words and gates account for only 0.015 µW of the increase. The
per-instance groups above explain part of the whole-chip change.
The remaining difference includes the other registers, logic and
routing. The two layouts have different placement and clock trees.

The [gate-level bench](../test/power_tb.v) ran the same programs,
input counts and measurement windows at 60 MHz for both designs.
OpenSTA read the activity of each routed netlist with its own extracted
parasitics. VCD annotation covered 67,312 pins in the new build and
67,809 previously, with zero unannotated pins in all 90 reports.
Values are estimates from functional gate simulation and library
models. They exclude external transceivers, board power and physical
glitch activity unavailable in a zero-delay simulation. Small differences
may fall within modeling uncertainty.

## Timing at 60 MHz

The 8 × 4 design has two 256 × 64 SRAMs. Post-route STA uses a 16.666 ns
clock, 250 ps uncertainty, 20% I/O delays and 0.95/1.05 derates. All
three configured IHP PVT corners use nominal extracted interconnect.
Fast logic uses the −55 °C SRAM model. No other interconnect corners
were characterized. Setup and hold TNS are zero at every corner.

| Logic corner | Setup, ns | Hold, ns | Gate setup, ns | Gate hold, ns | Hold at affected pins, ps |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow · 1.08 V · 125 °C | +1.863482 | +0.199836 | +2.273255 | +0.792402 | +622.110 |
| Typical · 1.20 V · 25 °C | +6.732178 | +0.272758 | +7.743439 | +0.381743 | +297.022 |
| Fast · 1.32 V · −40 °C | +8.930784 | +0.100846 | +10.693954 | +0.163477 | +113.602 |

The slow setup path starts at `lane1.sram/A_DOUT[46]` and ends at
`lane1.rx_used[2]`. The fast hold path connects `lane1.partial[35]`
to `lane1.partial[39]` in the loader. No removed cell reaches that
destination. The gate columns cover all 27 integrated gates. The last
column covers only the 374 timed destinations downstream of removals.

## Configuration and placement

In each [packet engine](../src/packet_engine.v), the polynomial, seed,
final XOR mask and expected residue each have a 32-bit register bank
clocked through its own IHP gate. An uncancelled decode pulses the
selected word. Initialization resets all four words together. The byte
counter retains its own gate. The change preserves the program format
and instruction latency. The FIFOs still use one gate per ring.

The mapped design retains 1,935 flip-flops. Tracing the logic from each
D input to its sequential sources showed that 1,516 bits can feed back
to themselves, down from 1,772. All 256 packet configuration loops
disappeared. The number of two-input mux cells fell from 867 to 609.
The four fields on each lane now share the argument data bus.

The [clock adjustment](../scripts/clock_input.tcl) keeps the ×8 primary
driver and ×2 downstream buffers. The new CTS topology allowed a total
of 14 balancing stages to be trimmed. The [route check](../scripts/hold_eco.py)
matched all 56 primary clock route records between this build's first
detailed route and the final layout. The original global routing
adjustment of 0.30 was retained.

| Routed metric | [Previous single-gate FIFO](fifo-single.md) | With packet field gates |
| --- | ---: | ---: |
| Worst setup, ns | 1.484271 | 1.863482 |
| Worst hold, ps | 87.823 | 100.846 |
| Integrated gates | 19 | 27 |
| Clock buffers | 739 | 811 |
| Hold cells before pruning | 3,058 | 2,798 |
| Hold cells after pruning | 2,729 | 2,443 |
| All timing repair buffers | 5,211 | 4,944 |
| Standard cells | 22,519 | 22,286 |
| Standard-cell area, µm² | 307,967 | 301,923 |
| Core utilization | 40.92% | 40.42% |
| Wire length, µm | 983,734 | 1,002,999 |
| Vias | 145,690 | 145,285 |

## One removal per destination

1. The [selector](../scripts/select_holds.py) considered 1,967 local
   single-load cells on the first extracted route. For each cell it
   estimated the remaining hold slack without its delay arc in each
   corner. 620 passed the 110 ps screen. Of those, 617 also cleared the
   direct register allowance described below.
2. The [fanout walk](../scripts/hold_paths.tcl) records **every**
   downstream endpoint, including alternate paths. The selector prefers
   fewer affected endpoints, then greater worst-corner margin and finally
   the cell name to break ties. Once a removal claims a pin, no other
   removal may reach it. The earlier [feedback study](feedback-holds.md)
   applied its cap to additional candidates on a different placement.
   This build uses one cap across the whole selection.
3. All 356 chosen cells passed two combined zero-delay probes. The lowest
   projected margin was 110.824 ps. Of the 356, 284 had been inserted
   after CTS and 72 after global routing. A different register with
   48.853 ps of projected hold slack received one protective delay.
   The final count is 2,798 − 356 + 1 = **2,443**.
4. After routing, signoff uses fresh extraction with all timing arcs
   enabled. The [clock and margin checker](../scripts/check_clocks.py)
   verifies 368 register D pins, five SRAM address inputs and one gate
   enable at every corner. The fanout walk also encountered an antenna
   load and an unused logic output with no finite timing checks. All 376
   pins are distinct. Every removal has at least one timed destination.

### Why direct register loads have a reserve

In a first route with 357 removals, one packet phase input fell from
113.355 ps in the combined timing probe to 106.445 ps after rerouting.
Masking the cell arc leaves the original loading and wires in place.
The final selector reserves another **10 ps** when the immediate load is
a flip-flop. This retained both marginal direct delays and allowed one
different candidate covering two destinations. The final check requires
**110 ps after extraction** at every timed destination affected by
pruning. The chip-wide check retains the original signoff constraints.

### Where the repairs went

The [hold report](../scripts/hold_report.py) assigns each delay cell to
its tightest reported path across the three corners. A cell may serve
several paths and the limiting path can change after routing. Before
the edit, 186 of the 356 selected cells were assigned to feedback paths.

| Limiting path on each final layout | Previous | New | Change |
| --- | ---: | ---: | ---: |
| Register feeding itself | 1,635 | 1,283 | −352 |
| Other register on same branch | 607 | 578 | −29 |
| Different clock branch | 139 | 263 | +124 |
| SRAM input | 347 | 319 | −28 |
| Gate enable | 1 | 0 | −1 |
| **Total** | **2,729** | **2,443** | **−286** |

Packet branch feedback fell from 822 to 522. The four configuration
fields went from 252 feedback repairs to zero. They still need 41
repairs on incoming argument paths, up from 13. FIFO storage feedback
fell from 288 to 233 across the four rings. The different placement
and new clock branches increased cross-branch repairs. These figures
compare two complete physical implementations.

## Verification

- Verilator lint and 107 Python checks passed. The FIFO bench passed
  264 cases over 6,400 cycles. All 51 RTL tests passed with each of
  the one-, two- and four-bank FIFO choices. The physical results in
  this report cover only the single-gate FIFO design.
- The final netlist passed the 45 functional cases and the
  [field clock test](../test/field_checks.py). This includes a watchdog
  timeout during decode on each lane. The structural checker traced
  all 256 packet configuration bits and 256 FIFO storage bits.
- All 27 clock gates passed enable setup and hold checks at every
  corner. The powered netlist connects all 27 gates to VPWR and VGND.
  Both rails passed connectivity, with worst reported voltage drops
  of 65.0 µV and 56.8 µV respectively.
- Routing, antenna, overlap, LVS and pin connectivity passed. Final
  reports show zero slew, fanout, capacitance and filtered parasitic
  annotation violations. The GDS and OASIS comparison matched on
  28 layers, including mask geometry, labels and instance placement.
- Tiny Tapeout passed all 10 prechecks, including the full IHP KLayout
  DRC. The project runs this check through Tiny Tapeout. The separate
  LibreLane Magic and KLayout DRC steps are disabled.

## Reproduction

From the project root in WSL, run `make verify`, `make hold-report`
and `make power`. For this build the LibreLane stages ran in batches
from synthesis through extraction, incremental routing and final signoff.
The functional simulations ran in disjoint groups on the same netlist.
The trial and final routes started from the same first extraction.

The active results are in `runs/wokwi/final`, `tt_submission`,
`tt/precheck/reports`, `test/output/holds` and `test/output/power`.
The pruning step saves `selection.csv` and `destinations.csv`. The
reports in `runs/wokwi/clock-checks` record each affected pin's
extracted hold slack alongside clock enable checks. The local comparison
archive is under `.tools/config-gates/` and `test/output/config-gates/`.
