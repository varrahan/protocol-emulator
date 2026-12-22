# Execution clock gating at 60 MHz

This historical study covers the twelve-gate layout used as the reference
for [watchdog clock gating](power-watchdog.md).

The final design reduces estimated core power in all 24 comparisons.
At the typical corner, stopped power falls from 1.820 to 0.588 mW and an
empty TX wait falls from 1.874 to 0.594 mW. Long timed waits save 41.3%.
A guarded wait saves 24.6% because its deadline counter and context
remain active. The clock tree accounts for 0.424 mW of the 0.588 mW
stopped total.

All three builds run the same revision 3 programs on the same 8 × 4 IHP
outline with the same timing constraints and clock tree settings. The
baseline is the previous **eight-gate** layout with SRAM access suppression
and clock gates for the loader, context and FIFO storage. The first
trial adds an execution gate and a timing gate to each channel, bringing the total to twelve. It also enables the ALU
context only on a predicate hit or when needed for a guard, capture or
initialization. See [the clock behavior](architecture.md#execution-clock-gating)
and the [earlier power study](power-history.md).

On the first twelve-gate layout, stopped power and empty TX wait power
fell at the typical corner. The clock tree used an additional 0.394 mW
during UART and the sequential cells saved 0.284 mW. With other changes
to cell and wire power, UART rose 5.8%. Timed waits also cost more.

The final twelve-gate layout reuses the execution gate for queue heads,
pointers, counts and TX staging. Host FIFO writes and pops wake that
branch. Loader bookkeeping shares the staging-word gate. This keeps
the same twelve gates and lets more registers sleep between events. Both
channels still complete a 5 MHz SPI byte in 104 system clocks, with
19 pulses on each execution clock.

## Estimated core power

OpenSTA estimates include internal, switching and leakage power in mW.
Savings are relative to the previous eight-gate layout for the same
workload and corner. The expanded bench reproduced all 15 original baseline estimates
exactly. Nine more cases cover timed delays, armed guards and one active
channel at the three corners.

### Typical, 1.20 V, 25 °C

| Workload | Previous | Trial | Final | Savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 1.820 | 1.466 | 0.588 | 67.7% |
| TX wait | 1.874 | 1.472 | 0.594 | 68.3% |
| Timed wait | 1.864 | 1.973 | 1.094 | 41.3% |
| Guarded wait | 3.555 | 3.368 | 2.679 | 24.6% |
| UART | 1.883 | 1.991 | 1.106 | 41.3% |
| Single SPI | 1.929 | 1.888 | 0.981 | 49.1% |
| Dual SPI | 2.026 | 2.248 | 1.432 | 29.3% |
| Pulses | 1.899 | 2.027 | 1.147 | 39.6% |

### Slow, 1.08 V, 125 °C

| Workload | Previous | Trial | Final | Savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 1.433 | 1.149 | 0.452 | 68.5% |
| TX wait | 1.480 | 1.155 | 0.458 | 69.0% |
| Timed wait | 1.471 | 1.554 | 0.856 | 41.8% |
| Guarded wait | 2.816 | 2.661 | 2.113 | 25.0% |
| UART | 1.491 | 1.572 | 0.866 | 41.9% |
| Single SPI | 1.526 | 1.489 | 0.766 | 49.8% |
| Dual SPI | 1.609 | 1.780 | 1.126 | 30.0% |
| Pulses | 1.505 | 1.602 | 0.899 | 40.3% |

### Fast, 1.32 V, −40 °C logic

| Workload | Previous | Trial | Final | Savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 2.378 | 1.949 | 0.860 | 63.8% |
| TX wait | 2.446 | 1.956 | 0.867 | 64.5% |
| Timed wait | 2.432 | 2.577 | 1.486 | 38.9% |
| Guarded wait | 4.521 | 4.305 | 3.458 | 23.5% |
| UART | 2.456 | 2.600 | 1.502 | 38.8% |
| Single SPI | 2.516 | 2.477 | 1.349 | 46.4% |
| Dual SPI | 2.640 | 2.926 | 1.912 | 27.6% |
| Pulses | 2.477 | 2.645 | 1.552 | 37.3% |

### Stopped at the typical corner

| Group | Previous (mW) | New (mW) |
| --- | ---: | ---: |
| Sequential | 1.0191 | 0.1529 |
| Clock | 0.7902 | 0.4240 |
| Combinational | 0.0059 | 0.0058 |
| Macro | 0.0054 | 0.0054 |

The baseline, trial and final layouts had 36,346, 35,934 and 36,226
annotated pin activities per case. All had zero missing annotations.
Host decoding and input synchronization remain clocked. During
a timed wait the timing counters run. WATCH also clocks the context
while its deadline counts down. Host FIFO traffic, transfer actions, matches, branches and interrupts
can wake the execution registers.

## How the comparison was run

Each netlist was simulated with the same [activity bench](../test/power_tb.v).
Both channels load identical images. The clock runs through every window,
including stopped operation. Loading and TX prefill are outside the
measurement. The single-channel case starts only channel 1.

| Case | System clocks | Operation |
| --- | ---: | --- |
| Stopped | 1,024 | Both programs loaded, no start |
| TX wait | 1,024 | Both UART programs start with empty TX queues |
| Timed wait | 8,192 | Change each P0 high at 4,096 and low at 8,192 |
| Guarded wait | 4,096 | Wait for a pin with an 8,192-clock WATCH deadline armed |
| UART | 5,212 | One 8N1 frame per channel at nominal 115200 baud |
| Single SPI | 833 | Eight loopback bytes at 5 MHz on channel 1, channel 0 stopped |
| Dual SPI | 833 | Eight 5 MHz loopback bytes per channel |
| Pulses | 4,817 | Eight bytes of data-dependent high times per channel |

Run `make power` after `make harden` in WSL. To compare another saved
layout, set `RUN` to its run directory and `POWER_OUT` to a different
report directory. Each run produces a `power.csv` and one OpenSTA report
per workload and corner. The profiler uses each layout's own nominal
SPEF, resolved constraints and gate netlist. It checks for complete VCD
annotation and uses the same functional simulation at all three corners.
The fast standard cells are at −40 °C and the fast SRAM model is at −55 °C.

The comparison includes the effects of rerouting, clock tree synthesis
and timing repair. Clock gating reduces switching with the supply rails
connected. There is no independent power domain. The gate models have
no SDF delays and omit delay-induced glitches. External pads, pull-ups,
board power and analog effects are excluded. These estimates describe
the stated workloads and are not silicon measurements.
