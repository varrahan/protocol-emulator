# Clock tree power at 60 MHz

This comparison records the fourteen-gate layout before the shared
parent gate. See the [shared-gate power results](power.md) for the next change.

The new tree reduced estimated core power in all 39 matched comparisons.
Savings range from **22.9%** for SPI channel 0 at the fast corner to
**31.3%** for capture with a deadline at the slow corner. Clock-group
power fell 31.2–54.9%. The [clock tree study](clock-study.md) gives timing margins and
implementation details.

Both 8 × 4 layouts use the same RTL, synthesis result, pre-CTS placement,
14 gates, 75 µm buffer spacing and 16.666 ns constraints. The reference
is the [watchdog layout](power-watchdog.md) at `5a0d4a5`. The clean
build uses 413 ×2 buffers and a single ×8 buffer at the clock input.
Timing repair, antenna diodes and routing are included in the comparison.

## SPI and stopped power

Channel 1 originally used eight ×16 timing leaves where channel 0 used
eight ×8 leaves. Both now use ×2. With the same eight loopback bytes
at 5 MHz, the typical gap fell 99.1%. The remaining difference is
small relative to the precision of these models.

| SPI channel 1 minus channel 0 | Previous | New |
| --- | ---: | ---: |
| Slow | +39.094 µW | +1.553 µW |
| Typical | +48.494 µW | +0.440 µW |
| Fast | +61.524 µW | +0.072 µW |

The ungated tree also benefits when both channels stop. At the typical
corner, clock-group power in that workload fell from 0.4275 to
0.2652 mW, accounting for 0.1623 mW of the 0.1637 mW core reduction.
The [clock tree study](clock-study.md) traces the per-buffer differences
and covers the other driver configurations.

## Post-route core power

Previous and new values are total core power in mW. The two savings
columns use the corresponding reference total or clock group at the
same corner and workload. Percentages use unrounded report values.

### Typical, 1.20 V and 25 °C

| Workload | Previous | New | Core savings | Clock savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 0.5916 | 0.4279 | 27.7% | 38.0% |
| TX wait | 0.5978 | 0.4337 | 27.4% | 38.0% |
| Pin guard | 0.5885 | 0.4250 | 27.8% | 37.9% |
| Capture | 1.5199 | 1.0550 | 30.6% | 50.7% |
| Deadline | 0.8510 | 0.5985 | 29.7% | 45.5% |
| Capture + deadline | 1.7841 | 1.2301 | 31.1% | 53.2% |
| PS/2 RX | 0.8297 | 0.5854 | 29.4% | 45.0% |
| Timed wait | 1.0957 | 0.7877 | 28.1% | 46.3% |
| UART TX | 1.1083 | 0.7998 | 27.8% | 46.4% |
| Pulses | 1.1552 | 0.8348 | 27.7% | 46.8% |
| SPI channel 0 | 1.0030 | 0.7498 | 25.2% | 42.8% |
| SPI channel 1 | 1.0515 | 0.7502 | 28.7% | 47.5% |
| Dual SPI | 1.4607 | 1.0700 | 26.7% | 49.2% |

### Slow, 1.08 V and 125 °C

| Workload | Previous | New | Core savings | Clock savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 0.4544 | 0.3245 | 28.6% | 41.3% |
| TX wait | 0.4612 | 0.3309 | 28.3% | 41.3% |
| Pin guard | 0.4541 | 0.3242 | 28.6% | 41.2% |
| Capture | 1.1935 | 0.8247 | 30.9% | 52.5% |
| Deadline | 0.6640 | 0.4631 | 30.3% | 48.4% |
| Capture + deadline | 1.4052 | 0.9654 | 31.3% | 54.9% |
| PS/2 RX | 0.6477 | 0.4529 | 30.1% | 47.9% |
| Timed wait | 0.8578 | 0.6123 | 28.6% | 48.8% |
| UART TX | 0.8677 | 0.6216 | 28.4% | 48.8% |
| Pulses | 0.9051 | 0.6501 | 28.2% | 49.2% |
| SPI channel 0 | 0.7825 | 0.5806 | 25.8% | 45.4% |
| SPI channel 1 | 0.8216 | 0.5822 | 29.1% | 50.1% |
| Dual SPI | 1.1484 | 0.8372 | 27.1% | 51.3% |

### Fast, 1.32 V and −40 °C

| Workload | Previous | New | Core savings | Clock savings |
| --- | ---: | ---: | ---: | ---: |
| Stopped | 0.8641 | 0.6604 | 23.6% | 31.3% |
| TX wait | 0.8718 | 0.6676 | 23.4% | 31.3% |
| Pin guard | 0.8584 | 0.6549 | 23.7% | 31.2% |
| Capture | 2.0148 | 1.4326 | 28.9% | 46.2% |
| Deadline | 1.1870 | 0.8702 | 26.7% | 39.1% |
| Capture + deadline | 2.3455 | 1.6499 | 29.7% | 49.1% |
| PS/2 RX | 1.1602 | 0.8536 | 26.4% | 38.5% |
| Timed wait | 1.4886 | 1.1037 | 25.9% | 40.7% |
| UART TX | 1.5048 | 1.1193 | 25.6% | 40.8% |
| Pulses | 1.5631 | 1.1628 | 25.6% | 41.3% |
| SPI channel 0 | 1.3771 | 1.0616 | 22.9% | 37.1% |
| SPI channel 1 | 1.4386 | 1.0617 | 26.2% | 41.5% |
| Dual SPI | 1.9482 | 1.4596 | 25.1% | 44.2% |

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

Run `make power` in WSL after hardening. Use `RUN` and `POWER_OUT` to
select a saved layout and a separate output directory. The
[bench](../test/power_tb.v) excludes program loading and TX prefill.
It checks the expected guard state, captured width, PS/2 byte and FIFO
depths. The reference was rerun with this same bench and reproduced
all 39 previous results. The power reports show complete VCD coverage
of 36,650 reference pin activities and 36,682 new pin activities per
case. The clean build also matched all 39 results from the selected
trial.

OpenSTA uses each layout's extracted nominal SPEF, functional gate VCD,
resolved constraints and matching IHP cell and memory libraries. The fast
SRAM model is at −55 °C and the fast logic model at −40 °C. The estimates
include internal, switching and leakage power. They exclude delay-induced
glitches, external pads, board power and pull-ups. Supplies stay connected.
Silicon measurements remain outstanding.
