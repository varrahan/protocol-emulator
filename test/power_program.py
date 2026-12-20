# SPDX-License-Identifier: Apache-2.0
"""Generate the exact program memory used by the gate power bench."""
import sys

from examples.programs import EXAMPLES
from tools.assembler import Program, pattern


def program(name):
    p = Program()
    if name == "delay":
        p.emit("after", 4096, pins="---1")
        p.emit("after", 4096, pins="---0", hit=0)
    elif name == "guard":
        p.watch(timeout=8192, on_timeout="expired")
        p.emit("pins", pattern("---1"), op="cmp")
        p.label("expired")
        p.emit(op="halt")
    else:
        return EXAMPLES[name]()
    return p


if __name__ == "__main__":
    words = program(sys.argv[1]).words()
    with open(sys.argv[2], "w") as f:
        for word in words:
            print(f"{word:016x}", file=f)
    print(len(words))
