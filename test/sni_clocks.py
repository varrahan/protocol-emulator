# SPDX-License-Identifier: Apache-2.0
"""Repeatable 10 MHz SNI clock stress. All times are in femtoseconds."""

import random

BIT = 100_000_000
JITTER = 8_000_000
EDGES = 1312
# Initial and final frequency errors in ppm, first RX then TX.
PROFILES = (
    (-100, -100, 100, 100),
    (100, 100, -100, -100),
    (-100, -100, -100, -100),
    (100, 100, 100, 100),
    (-100, 100, 100, -100),
    (100, -100, -100, 100),
)


def clock_edges(seed, start_ppm, end_ppm, stride):
    """Return rising edges, anchoring the first period for phase-boundary tests."""
    rng = random.Random(seed)
    jitter = [0, 0] + [rng.randint(-JITTER, JITTER) for _ in range(EDGES - 3)] + [0]
    # Exercise the shortest possible period repeatedly throughout both frames.
    for i in range(4 + rng.randrange(30), EDGES - 3, stride):
        jitter[i], jitter[i + 1] = JITTER, -JITTER

    edges = [0, BIT]
    span = EDGES - 3
    nominal = BIT
    for i in range(span + 1):
        # Invert a linear frequency ramp and round each ideal period to 1 fs.
        rate = (1_000_000 + start_ppm) * span + (end_ppm - start_ppm) * i
        nominal += (BIT * 1_000_000 * span + rate // 2) // rate
        edges.append(nominal + jitter[i + 2])
    return edges


def sni_pulses(seed, profile, rx_high):
    """Yield RX period, TX period and RX high time for each pair of edges."""
    rx_start, rx_end, tx_start, tx_end = profile
    rx = clock_edges(seed, rx_start, rx_end, 47)
    tx = clock_edges(seed + 1, tx_start, tx_end, 53)
    for i in range(EDGES - 1):
        period = rx[i + 1] - rx[i]
        # Keep both halves in the 35–65 ns range on long and short cycles.
        lower = max(35_000_000, period - 65_000_000)
        upper = min(65_000_000, period - 35_000_000)
        assert lower <= upper
        yield period, tx[i + 1] - tx[i], min(upper, max(lower, rx_high))
    yield BIT, BIT, rx_high
