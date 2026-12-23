# SPDX-License-Identifier: Apache-2.0
"""Prepare full-width VCD vectors and an exact, settled power window for OpenSTA."""
from pathlib import Path
import argparse
import os
import re
import tempfile


def normalize(data, cycles=None):
    """Expand legal compact Icarus binary changes, preserving X/Z extension."""
    header, sep, values = data.partition(b'$enddefinitions $end\n')
    if not sep or not re.search(rb'\$timescale\s+1ps\s+\$end', header):
        raise ValueError("Expected a 1 ps Icarus VCD")
    widths = {}
    for size, key in re.findall(rb'^\$var \S+ (\d+) (\S+) ', header, re.M):
        if widths.setdefault(key, int(size)) != int(size):
            raise ValueError("Aliased VCD variables with inconsistent widths")
    if cycles is not None:
        # Dump-off assigns X to every recorded variable, which creates
        # spurious half transitions in a power analysis. The bench schedules
        # this action 1 ps after the final falling clock edge has settled.
        body, sep2, _ = values.partition(b'\n$dumpoff\n')
        if not sep2:
            raise ValueError("Missing final dump-off")
        body, end = body.rsplit(b'\n#', 1)
        first = int(body.split(b'\n#', 1)[1].split(b'\n', 1)[0])
        last = int(body.rsplit(b'\n#', 1)[1].split(b'\n', 1)[0])
        if int(end) != last + 1 or last - first != int(cycles) * 16666:
            raise ValueError("VCD window length does not match the requested cycles")
        values = body + b'\n'
    if b'$dumpoff' in values:
        raise ValueError("Unexpected dump-off in measurement window")

    def expand(m):
        word, key = m.groups()
        if len(word) > widths[key]:
            raise ValueError("Oversized VCD vector")
        fill = word[:1] if word[:1] in b'xXzZ' else b'0'
        return b'b' + word.rjust(widths[key], fill) + b' ' + key

    return header + sep + re.sub(rb'^b([10xXzZ]+) (\S+)$', expand, values, flags=re.M)


def prepare(path, cycles):
    data = normalize(path.read_bytes(), cycles)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vcd", type=Path)
    parser.add_argument("cycles", type=int)
    args = parser.parse_args()
    prepare(args.vcd, args.cycles)

