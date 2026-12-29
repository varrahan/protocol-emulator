# SPDX-License-Identifier: Apache-2.0
"""Build a comparison instance with only the shared sleep gate forced open."""
from pathlib import Path
import sys

src, dst = map(Path, sys.argv[1:])
text = src.read_text()
for old, new in [
    ("module tt_um_varrahan_protocol_emulator", "module always_clocked_reference"),
    (".GATE(reset || request || need_core)", ".GATE(1'b1)"),
]:
    if text.count(old) != 1:
        raise ValueError("unexpected clock topology: " + old)
    text = text.replace(old, new)
dst.write_text(text)
