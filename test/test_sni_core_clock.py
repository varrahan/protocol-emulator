# SPDX-License-Identifier: Apache-2.0
"""Timing invariants for the SNI core clock generator."""

from itertools import islice
import unittest

from sni_core_clock import PERIOD, core_edges


class CoreClockTest(unittest.TestCase):
    def test_nominal(self):
        for n, (rise, fall) in enumerate(islice(core_edges(50, 0, 123), 128)):
            self.assertEqual(rise, n * PERIOD + PERIOD // 2)
            self.assertEqual(fall, (n + 1) * PERIOD)

    def test_jitter_and_pulse_widths(self):
        for duty in (45, 49, 50, 51, 55):
            for jitter in (50, 100, 125):
                with self.subTest(duty=duty, jitter=jitter):
                    edges = list(islice(core_edges(duty, jitter, 601000), 1024))
                    self.assertEqual(edges, list(islice(core_edges(duty, jitter, 601000), 1024)))
                    self.assertNotEqual(edges, list(islice(core_edges(duty, jitter, 601001), 1024)))
                    high = PERIOD * duty // 100
                    amp = jitter * 1000
                    for n, (r, f) in enumerate(edges):
                        base = n * PERIOD + PERIOD // 2
                        self.assertLessEqual(abs(r - base), amp)
                        self.assertLessEqual(abs(f - base - high), amp)
                    for samples, ideal in (
                        ([f - r for r, f in edges], high),
                        ([a - f for (_, f), (a, _) in zip(edges, edges[1:])], PERIOD - high),
                        ([a - r for (r, _), (a, _) in zip(edges, edges[1:])], PERIOD),
                    ):
                        self.assertEqual((min(samples), max(samples)), (ideal - 2 * amp, ideal + 2 * amp))

    def test_directed_launch(self):
        edges = list(islice(core_edges(55, 125, 1, focus=100), 103))
        self.assertEqual(edges[102][1] - edges[100][0], 2 * PERIOD + PERIOD * 55 // 100 + 250_000)

    def test_invalid_clock(self):
        for duty, jitter in ((0, 0), (100, 0), (50, -1), (50, 4167)):
            with self.assertRaises(ValueError):
                next(core_edges(duty, jitter, 1))


if __name__ == "__main__":
    unittest.main()
