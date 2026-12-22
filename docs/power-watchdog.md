# Watchdog clock gating at 60 MHz

This historical comparison covers the first fourteen-gate layout. It
is the reference for the [clock tree power comparison](power-clock-tree.md).

The previous design had twelve integrated clock gates. An armed WATCH
kept the entire context bank active. Each channel now uses one more
IHP clock gate for its 16-bit countdown. A pending deadline alone leaves
the ALU registers, pulse capture, transfer limits and WATCH configuration
idle. A pin-only guard uses synchronized inputs and a combinational
comparison without running the counter. The [architecture](architecture.md#watchdog-and-capture-clocks)
describes interrupt priority and wake-up behavior.

At the typical corner, the two channels waiting with deadlines use
0.851 mW combined, down from 2.679 mW. A pin-only guard uses 0.588 mW
and PS/2 reception uses 0.830 mW. Comparing all three corners, the
deadline savings range from 65.7% to 68.6%. The new layout has smaller
setup margin but still [meets 60 MHz](physical.md).

### Effect of workload mix

With both channels stopped, the typical estimate rises by 3.54 µW.
With both waiting on deadlines, it falls by 1.828 mW. If the chip only
alternates between these two cases, the new layout breaks even at
0.193% of time spent in the deadline workload. This is the idle penalty
divided by the sum of the idle penalty and the deadline savings. It
assumes long windows and excludes loading and transitions. A one-channel
deadline or a different background workload needs its own estimate.

SPI depends on the channel. With identical loopback bytes, typical
power dropped 3.7% on channel 0 and rose 7.2% on channel 1. Channel 0
takes 1.003 mW on the first fourteen-gate layout versus 1.051 mW on channel 1.
Both channels together use 2.0% more than before. The comparison
includes physical differences between the routed clock branches.
The [clock tree study](clock-study.md) traces the difference to individual
buffers and compares six alternative trees from the same placement.

## Post-route core power

The tables compare total core power in mW. Savings are calculated from
unrounded totals for the same workload, voltage and temperature. Negative
savings indicate an increase. Both layouts use the same 8 × 4 outline,
constraints, 75 µm clock buffer spacing, test programs and activity windows.
Their placement, routing, clock distribution and timing repairs differ.

### Typical, 1.20 V, 25 °C

| Workload | Previous | New | Savings |
| --- | ---: | ---: | ---: |
| Deadline | 2.679 | 0.851 | 68.2% |
| Pin guard | 2.638 | 0.588 | 77.7% |
| Capture | 1.650 | 1.520 | 7.9% |
| Capture + deadline | 2.717 | 1.784 | 34.3% |
| PS/2 | 2.491 | 0.830 | 66.7% |
| Stopped | 0.588 | 0.592 | -0.6% |
| TX wait | 0.594 | 0.598 | -0.6% |
| Timed wait | 1.094 | 1.096 | -0.2% |
| UART | 1.106 | 1.108 | -0.2% |
| SPI, channel 0 | 1.041 | 1.003 | 3.7% |
| SPI, channel 1 | 0.981 | 1.051 | -7.2% |
| Dual SPI | 1.432 | 1.461 | -2.0% |
| Pulses | 1.147 | 1.155 | -0.7% |

### Slow, 1.08 V, 125 °C

| Workload | Previous | New | Savings |
| --- | ---: | ---: | ---: |
| Deadline | 2.113 | 0.664 | 68.6% |
| Pin guard | 2.078 | 0.454 | 78.2% |
| Capture | 1.297 | 1.194 | 7.9% |
| Capture + deadline | 2.145 | 1.405 | 34.5% |
| PS/2 | 1.963 | 0.648 | 67.0% |
| Stopped | 0.452 | 0.454 | -0.6% |
| TX wait | 0.458 | 0.461 | -0.6% |
| Timed wait | 0.856 | 0.858 | -0.2% |
| UART | 0.866 | 0.868 | -0.2% |
| SPI, channel 0 | 0.813 | 0.782 | 3.7% |
| SPI, channel 1 | 0.766 | 0.822 | -7.2% |
| Dual SPI | 1.126 | 1.148 | -2.0% |
| Pulses | 0.899 | 0.905 | -0.7% |

### Fast, 1.32 V, −40 °C logic

| Workload | Previous | New | Savings |
| --- | ---: | ---: | ---: |
| Deadline | 3.458 | 1.187 | 65.7% |
| Pin guard | 3.404 | 0.858 | 74.8% |
| Capture | 2.179 | 2.015 | 7.5% |
| Capture + deadline | 3.506 | 2.346 | 33.1% |
| PS/2 | 3.224 | 1.160 | 64.0% |
| Stopped | 0.860 | 0.864 | -0.5% |
| TX wait | 0.867 | 0.872 | -0.5% |
| Timed wait | 1.486 | 1.489 | -0.2% |
| UART | 1.502 | 1.505 | -0.2% |
| SPI, channel 0 | 1.426 | 1.377 | 3.4% |
| SPI, channel 1 | 1.349 | 1.439 | -6.6% |
| Dual SPI | 1.912 | 1.948 | -1.9% |
| Pulses | 1.552 | 1.563 | -0.7% |

## What changed during a deadline

| Typical power group (mW) | Previous | New |
| --- | ---: | ---: |
| Sequential | 1.1072 | 0.2770 |
| Clock | 1.5411 | 0.5493 |
| Combinational | 0.0293 | 0.0230 |
| Macro | 0.0016 | 0.0016 |

All 36,226 reference and 36,650 new pin activities were annotated in every case.

In the RTL activity test, the watchdog clock ticks 1,024 times after
loading a 1,024-clock deadline. The context and execution banks sleep for
1,023 clocks and wake on the expiry edge. A pin-only abort produces no
watchdog ticks. The [regression](../test/README.md) also covers count
replacement, disarming and concurrent pulse capture.

## Workloads

Both channels load identical programs. Each single SPI workload
starts one channel, using the same bytes for both runs. The other active cases start both channels together.
The clock keeps running during the stopped case.

| Case | Clocks | Operation per active channel |
| --- | ---: | --- |
| Deadline | 4,096 | Wait on a pin with an 8,192-clock timeout |
| Pin guard | 4,096 | Wait on a pin with a separate pin abort and no timeout |
| Capture | 4,096 | Measure a 2,048-clock pulse without a deadline |
| Capture + deadline | 4,096 | Measure the same pulse during an 8,192-clock timeout |
| PS/2 | 44,000 | Receive 0x1C at 15 kHz. Arm a 65,535-clock timeout after the start edge and disarm after the stop bit |
| Stopped | 1,024 | Program loaded, no start |
| TX wait | 1,024 | UART waiting for its first TX byte |
| Timed wait | 8,192 | Two 4,096-clock delays driving P0 high then low |
| UART | 5,212 | Transmit one 8N1 frame at nominal 115200 baud |
| SPI, channel 0 or 1 | 833 | Eight loopback bytes at 5 MHz with the other channel stopped |
| Dual SPI | 833 | Eight loopback bytes at 5 MHz per channel |
| Pulses | 4,817 | Eight bytes of data-dependent high times |

## Reproduction and limits

Run `make power` in WSL after hardening. Use `RUN` and `POWER_OUT` to
select a saved layout and a separate output directory. The
[bench](../test/power_tb.v) excludes program loading and TX prefill.
It checks the expected guard state, captured width, PS/2 byte and FIFO
depths. All 24 reference totals from the [execution gating study](power-execution.md)
were reproduced using the expanded bench.

OpenSTA uses each layout's extracted nominal SPEF, functional gate VCD,
resolved constraints and matching IHP cell and memory libraries. The fast
SRAM model is at −55 °C and the fast logic model at −40 °C. The estimates
include internal, switching and leakage power. They exclude delay-induced
glitches, external pads, board power and pull-ups. Supplies stay connected.
Silicon measurements remain outstanding.
