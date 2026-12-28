# SPDX-License-Identifier: Apache-2.0
"""Run the native toolchain for tests. Golden inputs are never build outputs."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BUILT = ROOT / "target" / "release"
PEC = BUILT / ("pec.exe" if os.name == "nt" else "pec")
GOLDEN = ROOT / "test" / "golden"
PROGRAMS = tuple(line.split()[1].removesuffix(".bin")
                 for line in (GOLDEN / "SHA256SUMS").read_text().splitlines())


def golden(name):
    return (GOLDEN / f"{name}.bin").read_bytes()


class Compilation(NamedTuple):
    assembly: str
    report: str


def compile_protocol(source, *, optimize=True, filename="test.pe"):
    """Capture pec's assembly on stdout and hardware report on stderr."""
    with TemporaryDirectory() as tmp:
        src = Path(tmp) / filename
        src.write_text(source, encoding="utf-8")
        command = [PEC, "compile", src, "--report"]
        if not optimize:
            command.append("--no-opt")
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise ValueError(result.stderr.strip())
        return Compilation(result.stdout, result.stderr)


def assemble(source):
    """Pass literal assembly, including randomized RTL fixtures, to pec."""
    if isinstance(source, list):
        source = "\n".join(source)
    with TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "fixture.asm", Path(tmp) / "fixture.bin"
        src.write_text(source, encoding="utf-8")
        result = subprocess.run([PEC, "assemble", src, "-o", out], capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"{result.stderr.strip()}\n{source}")
        return out.read_bytes()
