# SPDX-License-Identifier: Apache-2.0
"""Optional core clock for the paired SNI regression. Internal units are fs."""

from decimal import Decimal
from itertools import count
import os
import random


PERIOD = 16_666_000


def core_edges(duty_percent, jitter_ps, seed, *, focus=None):
    """Yield absolute rise and fall times, with bounded phase error on each edge.

    The nominal duty is applied before jitter. A focus cycle places the earliest
    rise there and the latest fall two cycles later for a directed TX check.
    """
    high = int(PERIOD * Decimal(str(duty_percent)) / 100)
    amplitude = int(jitter_ps) * 1000
    if amplitude < 0 or min(high, PERIOD - high) <= 2 * amplitude:
        raise ValueError("Core jitter must be nonnegative and leave both pulses positive")
    rng = random.Random(seed)
    # Force both signs of the worst half-cycle and period errors every 64 cycles.
    extrema = {3: (1, -1), 4: (-1, 1), 5: (-1, -1), 6: (1, 1)}
    for n in count():
        rise = rng.randint(-amplitude, amplitude)
        fall = rng.randint(-amplitude, amplitude)
        if n % 64 in extrema:
            r, f = extrema[n % 64]
            rise, fall = r * amplitude, f * amplitude
        if focus is not None:
            if n == focus:
                rise = -amplitude
            if n == focus + 2:
                fall = amplitude
        base = n * PERIOD + PERIOD // 2
        yield base + (rise if n else 0), base + high + fall


def start_sni_clock(dut):
    """Drive the skew fixture at 1 fs precision, including reset and image loading."""
    import cocotb
    from cocotb.triggers import Timer

    duty = os.environ.get("SNI_CORE_DUTY_PCT", "50")
    jitter = int(os.environ.get("SNI_CORE_JITTER_PS", "0"))
    seed = int(os.environ.get("SNI_CORE_SEED", "601000"))
    dut._log.info("SNI core duty %s%%, edge jitter ±%d ps, seed %d", duty, jitter, seed)

    async def drive():
        dut.clk.value = 0
        previous = 0
        for rise, fall in core_edges(duty, jitter, seed):
            await Timer(rise - previous, unit="fs")
            dut.clk.value = 1
            await Timer(fall - rise, unit="fs")
            dut.clk.value = 0
            previous = fall

    cocotb.start_soon(drive())
