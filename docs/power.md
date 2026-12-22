# Revision 3 shared clock gate power at 60 MHz

For the latest revision 4 power estimates, see [packet bank and clock trimming results](packet-banks.md).

The shared clock gate reduces estimated stopped core power by
**46.8% slow, 44.6% typical and 36.0% fast**. It preserves both
synchronizer stages on every input. The 36 active workload and
corner pairs consume **2.55–8.75% more power**. Both layouts use
the same 8 × 4 floorplan, ×2 clock buffers, ×8 primary input buffer,
75 µm buffer spacing and 16.666 ns signoff constraints.

The reference is the [fourteen-gate tree](power-clock-tree.md).
The new layout implements the [shared parent gate](architecture.md#shared-clock-gate)
and [hold repair](physical.md) selected in the [stopped-power
study](always-on.md). The comparisons include the full cost of the
new tree, buffer placement, hold repair and routing.

## Where the saving comes from

In the quiet window at the typical corner, only **32 of 462** clock
buffers and **32 of 987** flops receive clock edges. Both SRAM clock
pins stay low. Previously, 60 of 414 buffers and 47 flops clocked along
with both memory ports. All 14 local gate outputs stay quiet in either
case. Both designs keep their supplies connected.

| Typical stopped component | Previous µW | Shared gate µW |
| --- | ---: | ---: |
| Ungated clock buffers and dummy loads | 201.89 | 70.43 |
| Input synchronizers | 101.11 | 102.31 |
| Pin history and response bank | 48.39 | 0.04 |
| Integrated clock gate cells | 13.26 | 0.99 |
| Decoupling cells | 49.77 | 49.75 |
| Remaining logic, memory and idle branches | 13.52 | 13.60 |
| **Entire core** | **427.91** | **237.08** |

The groups above sum individual cell reports, so rounding can shift
the sum slightly. At the group level, OpenSTA reports 265.25 µW of
clock power before and 121.56 µW after. This already includes
decoupling leakage. The memory model reports 5.37 µW in both quiet
windows, even with the new clock gate closed.

### After STOP or HALT and during host activity

Both programs stay loaded. The short windows contain 1,024 quiet
cycles each. The noise and polling windows contain 3,072 cycles each
at the typical corner. All switching inputs in a noise test toggle
together at 5 MHz without a request. Reads alternate synchronized
pins and revision. Each read wakes the shared gate once. None clocks
a local gate.

| Both channels stopped | Previous µW | Shared gate µW | Savings | Shared clock pulses |
| --- | ---: | ---: | ---: | ---: |
| Quiet after loading | 427.9 | 237.1 | 44.6% | 0 |
| Host STOP after driving pins | 431.4 | 239.9 | 44.4% | 0 |
| HALT after pin abort | 433.3 | 241.2 | 44.3% | 0 |
| Eight pins toggling | 487.7 | 286.2 | 41.3% | 0 |
| Seven host payload bits toggling | 517.0 | 325.3 | 37.1% | 0 |
| Poll every 64 clocks | 433.3 | 246.5 | 43.1% | 48 |
| Poll every four clocks | 507.1 | 389.0 | 23.3% | 768 |

## Energy trade-off

An active channel keeps the parent tree running, even if its own
execution gate is waiting for a predicate. The new tree has 48 more buffers
overall. Every active case uses more clock-group power. During
typical dual SPI the clock group rises by 35.3 µW and the entire
core rises by 31.5 µW. At the same corner quiet idle saves 190.8 µW.

The typical single-channel SPI gap grows from 0.44 to 6.53 µW.
Both timing branches still use ×2 buffers. The corresponding
channel 1 minus channel 0 gap is 6.15 µW slow and 8.17 µW fast.

With active penalty A and stopped saving S in the same units,
the break-even fraction of time stopped is A / (A + S). **20% quiet
stopped time** covers the extra cost in any mix of the standard
active windows at each configured corner. The highest threshold is
just over 19.6% during capture. Frequent reads or noisy inputs reduce
S. This estimate excludes the energy of loading and switching modes.

The table gives the minimum fraction of quiet stopped time needed to
break even with each active workload.

| Active workload | Slow | Typical | Fast |
| --- | ---: | ---: | ---: |
| TX wait | 15.72% | 15.81% | 15.18% |
| Pin guard | 15.74% | 15.82% | 15.19% |
| Capture | 19.60% | 19.60% | 18.91% |
| Deadline | 14.87% | 14.85% | 14.19% |
| Capture + deadline | 18.81% | 18.71% | 17.99% |
| PS/2 RX | 15.08% | 14.94% | 14.32% |
| Timed wait | 16.61% | 16.71% | 16.11% |
| UART TX | 16.58% | 16.80% | 16.22% |
| Pulses | 15.37% | 15.60% | 15.00% |
| SPI channel 0 | 13.76% | 13.82% | 13.08% |
| SPI channel 1 | 15.95% | 16.13% | 15.57% |
| Dual SPI | 14.04% | 14.17% | 13.52% |

## Post-route core power

All totals are in mW. Positive savings indicate lower power.
Negative savings indicate higher power. Each percentage compares
the same workload and corner using unrounded total or clock-group power.

### Typical, 1.20 V and 25 °C

| Workload | Previous | New | Core savings | Clock savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 0.4279 | 0.2371 | 44.6% | 54.2% |
| TX wait | 0.4337 | 0.4696 | -8.3% | -13.2% |
| Pin guard | 0.4250 | 0.4609 | -8.4% | -13.2% |
| Capture | 1.0550 | 1.1015 | -4.4% | -10.2% |
| Deadline | 0.5985 | 0.6317 | -5.6% | -11.2% |
| Capture + deadline | 1.2301 | 1.2740 | -3.6% | -9.1% |
| PS/2 RX | 0.5854 | 0.6189 | -5.7% | -11.3% |
| Timed wait | 0.7877 | 0.8260 | -4.9% | -10.7% |
| UART TX | 0.7998 | 0.8383 | -4.8% | -10.7% |
| Pulses | 0.8348 | 0.8701 | -4.2% | -10.4% |
| SPI channel 0 | 0.7498 | 0.7804 | -4.1% | -11.0% |
| SPI channel 1 | 0.7502 | 0.7869 | -4.9% | -10.3% |
| Dual SPI | 1.0700 | 1.1015 | -2.9% | -8.9% |

### Slow, 1.08 V and 125 °C

| Workload | Previous | New | Core savings | Clock savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 0.3245 | 0.1726 | 46.8% | 62.2% |
| TX wait | 0.3309 | 0.3592 | -8.6% | -15.0% |
| Pin guard | 0.3242 | 0.3526 | -8.7% | -15.1% |
| Capture | 0.8247 | 0.8617 | -4.5% | -11.0% |
| Deadline | 0.4631 | 0.4896 | -5.7% | -12.5% |
| Capture + deadline | 0.9654 | 1.0005 | -3.6% | -9.8% |
| PS/2 RX | 0.4529 | 0.4798 | -6.0% | -12.7% |
| Timed wait | 0.6123 | 0.6425 | -4.9% | -11.8% |
| UART TX | 0.6216 | 0.6518 | -4.9% | -11.8% |
| Pulses | 0.6501 | 0.6777 | -4.2% | -11.5% |
| SPI channel 0 | 0.5806 | 0.6048 | -4.2% | -12.2% |
| SPI channel 1 | 0.5822 | 0.6110 | -5.0% | -11.5% |
| Dual SPI | 0.8372 | 0.8620 | -3.0% | -9.7% |

### Fast, 1.32 V and −40 °C

| Workload | Previous | New | Core savings | Clock savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 0.6604 | 0.4226 | 36.0% | 39.0% |
| TX wait | 0.6676 | 0.7102 | -6.4% | -9.8% |
| Pin guard | 0.6549 | 0.6975 | -6.5% | -9.8% |
| Capture | 1.4326 | 1.4881 | -3.9% | -8.5% |
| Deadline | 0.8702 | 0.9095 | -4.5% | -8.6% |
| Capture + deadline | 1.6499 | 1.7021 | -3.2% | -7.7% |
| PS/2 RX | 0.8536 | 0.8934 | -4.7% | -8.7% |
| Timed wait | 1.1037 | 1.1493 | -4.1% | -8.5% |
| UART TX | 1.1193 | 1.1654 | -4.1% | -8.5% |
| Pulses | 1.1628 | 1.2048 | -3.6% | -8.3% |
| SPI channel 0 | 1.0616 | 1.0974 | -3.4% | -8.6% |
| SPI channel 1 | 1.0617 | 1.1056 | -4.1% | -8.1% |
| Dual SPI | 1.4596 | 1.4968 | -2.5% | -7.3% |

## Workloads

Both channels load identical programs. Each single SPI workload
starts one channel, using the same bytes for both runs. The other active cases
start both channels together.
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

Run `make power` in WSL after hardening. Use `RUN` and `POWER_OUT`
to select a saved layout and separate output directory. The
[bench](../test/power_tb.v) excludes program loading and TX prefill.
It checks the guard state, captured width, PS/2 byte and FIFO depths.
The same bench reproduced all 39 reference measurements exactly.
All 39 new results also match the selected post-route trial.
Every profile has complete VCD coverage, with 36,682 reference and
36,466 new pin activities per case.

OpenSTA uses each layout's extracted nominal SPEF, functional gate VCD,
resolved constraints and matching IHP cell and memory libraries. The fast
SRAM model is at −55 °C and the fast logic model at −40 °C. The estimates
include internal, switching and leakage power. They exclude delay-induced
glitches, external pads, board power and pull-ups. Supplies stay connected.
Silicon measurements remain outstanding.
