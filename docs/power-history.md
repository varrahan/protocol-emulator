# Earlier revision 3 power estimates

These results precede [execution clock gating](power-execution.md). The eight-gate
layout labeled final below is the baseline for that comparison.

These are OpenSTA estimates of core power for the 8 × 4 layout at 60 MHz.
They use the digital timing models and activity of the two program banks,
standard cells and routed nets. All five workloads configure both channels.
The same programs and inputs were used across layouts.

## Comparison

The reference is the **integrated revision 3 baseline**, including the two
new programmable transfer units and pulse counters, loader gating and
read suppression. It is the first fully routed revision 3 design to meet
the three-corner timing target. Revision 2 has different functionality and
is excluded from the power delta.

| Build | Clock gates | CTS spacing | Core | Worst setup | Worst hold | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline | 2 | 160 µm | 29.86% | +2.7229 ns | +0.1380 ns | Pass |
| FIFO trial | 6 | 160 µm | 29.94% | +1.7961 ns | +0.0728 ns | Reject, four clock fanout errors per corner |
| FIFO trial with tighter spacing | 6 | 75 µm | 30.02% | +1.7999 ns | −0.0517 ns | Reject, fast-corner hold violation |
| FIFO, context and SRAM standby | 8 | 75 µm | 30.25% | +2.2052 ns | +0.1330 ns | Pass |

The first optimization clocks a 64-bit FIFO backing array only for a write
that reaches the array. The registered head bypasses storage on an empty
enqueue or a simultaneous replacement of the only element. The original
clock tree drove 16 loads from each of four buffers rated for eight.
Tightening buffer spacing corrected fanout, but one channel 1 write
pointer to storage path then missed hold. That route's power figures are
only diagnostic. No failed layout was used for the final GDS.

The second optimization clocks the byte register file, equality flag,
WATCH state, capture state and transfer limits together. The gate opens
for initialization, commands that update these registers, an active guard
or an armed measurement. The sequencer phase, host, synchronizers and PC
stay on the parent clock. All eight gates use the IHP integrated latch
cell. The two SRAMs use MEN=REN=WEN=0 on a parked row or stopped channel.
They still fetch on START and immediately on a taken interrupt. Loading
forces the proper write controls.

This is a new placement, so changes in clock buffering, routing and hold
repair are included in the comparison. The successful route has at least
+0.145 ns of reported fast hold slack on TX write-pointer to data paths.
The physical settings and electrical limits are common across the two
75 µm runs. The [current timing report](physical.md) covers the subsequent twelve-gate layout.

## Workloads and total modeled power

Each value includes dynamic and leakage power in mW. Savings compare the
baseline with the final layout. The middle column is the failed hold
trial and is included only to show the iteration history.

### Typical, 1.20 V

| Workload | Baseline | FIFO trial only | Final | Savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 4.377 | 3.217 | 1.820 | 58.4% |
| Waiting | 4.430 | 3.271 | 1.874 | 57.7% |
| UART | 4.451 | 3.289 | 1.883 | 57.7% |
| SPI | 4.782 | 3.579 | 2.026 | 57.6% |
| Pulses | 4.519 | 3.319 | 1.899 | 58.0% |

### Slow, 1.08 V

| Workload | Baseline | FIFO trial only | Final | Savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 3.484 | 2.560 | 1.433 | 58.9% |
| Waiting | 3.531 | 2.608 | 1.480 | 58.1% |
| UART | 3.554 | 2.629 | 1.491 | 58.1% |
| SPI | 3.849 | 2.872 | 1.609 | 58.2% |
| Pulses | 3.626 | 2.654 | 1.505 | 58.5% |

### Fast, 1.32 V

| Workload | Baseline | FIFO trial only | Final | Savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 5.527 | 4.104 | 2.378 | 57.0% |
| Waiting | 5.594 | 4.172 | 2.446 | 56.3% |
| UART | 5.620 | 4.195 | 2.456 | 56.3% |
| SPI | 6.051 | 4.574 | 2.640 | 56.4% |
| Pulses | 5.706 | 4.233 | 2.477 | 56.6% |

## Reproducing the profile

After hardening, run `make power` in WSL. [The bench](../test/power_tb.v)
drives the actual host pins and records the internal netlist activity
between falling edges. Initial configuration and FIFO prefill are outside
the VCD window. The windows are the same length for every layout.

| Case | Window | Operation per channel |
| --- | ---: | --- |
| Stopped | 1,024 clocks | Program loaded, no start, project selected and clock running |
| Waiting | 1,024 clocks | UART program waiting for the first byte |
| UART | 5,212 clocks | Send one 8N1 frame at nominal 115200 baud |
| SPI | 833 clocks | Eight 5 MHz mode 0 full-duplex transfers using MOSI-to-MISO loopback |
| Pulses | 4,817 clocks | Eight bytes with one of two programmed high times per bit |

The bench checks host acceptance, both running flags and the final queue
levels. Data and exact wire behavior are tested in the functional
regression. [The profiling script](../scripts/power.sh) supplies identical
activity to fast, typical and slow OpenSTA analyses, using the routed SPEF
and the matching SDC and IHP libraries. Every case requires zero unannotated
activity pins. The [CSV exporter](../scripts/power_report.py) checks
the consistency of the reported power groups. Its internal, switching
and leakage columns form a different breakdown of the same total as the
sequential, combinational, macro, clock and pad columns. Do not add the
two breakdowns together.

At the typical corner, stopped-channel power breaks down as follows.

| Group (mW) | Baseline | Final |
| --- | ---: | ---: |
| Sequential | 2.8001 | 1.0191 |
| Clock | 1.5282 | 0.7902 |
| Macro | 0.0426 | 0.0054 |
| Combinational | 0.0057 | 0.0059 |

At idle, the sequential cells account for 1.781 mW of the reduction and
the clock tree accounts for 0.738 mW. This comparison includes changes
in clock distribution and cell placement. It does not isolate the savings
from each gate. In the final layout, 36,346 pin activities were annotated
per case, with zero missing.

## Limits and next steps

Clock gating and memory access suppression reduce switching while the
supply remains connected. No internal rail is physically switched. The
available IHP standard-cell views do not provide a qualified power-switch,
isolation and retention set for an independent domain. The existing
Tiny Tapeout supply grid directly powers the two memories and the logic.
The program must still be reloaded on reset or deselection. External pull-ups,
I/O pads, board power and analog behavior are outside these estimates.

The simulation uses functional gate models without SDF. Glitches due to
unequal path delays and data-dependent analog behavior are not captured.
The results are workload-specific, with nominal interconnect extraction
and the fast SRAM model at −55 °C. They do not establish a peak power limit
or a silicon measurement. Recheck hold and clock gating after any change
to clock distribution. For the next experiment, profile longer waits and
one active channel alongside one stopped channel before considering a
coarser execution clock gate. Any wake-up path must preserve host response,
input history and abort latency.
