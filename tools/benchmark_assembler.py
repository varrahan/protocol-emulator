# SPDX-License-Identifier: Apache-2.0
"""Benchmark native assembly or end-to-end .pe compilation against frozen images."""
import argparse
import csv
import hashlib
import json
import os
import platform
import statistics
import subprocess
import tempfile
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "target" / "release"
EXT = ".exe" if os.name == "nt" else ""
PEC = RELEASE / ("pec" + EXT)
BENCH = RELEASE / "examples" / ("bench_assembler" + EXT)
GOLDEN = ROOT / "test" / "golden"
PROGRAMS = sorted(p.stem for p in GOLDEN.glob("*.bin"))


def cli(paths, samples, output, compiler, optimize):
    command = [PEC, "compile" if compiler else "assemble"]
    if not optimize:
        command.append("--no-opt")
    times = []
    images = {}
    for path in paths:
        reference = GOLDEN / f"{path.stem}.bin"
        expected = reference.read_bytes() if path.stem in PROGRAMS else None
        timings = []
        for run in range(samples + 1):
            start = perf_counter_ns()
            subprocess.run([*command, path, "-o", output], check=True)
            duration = perf_counter_ns() - start
            image = output.read_bytes()
            output.unlink()
            if expected is None:  # The handwritten buffer check has no golden image.
                expected = image
            if image != expected:
                raise ValueError(f"pec image mismatch for {path.stem}")
            if run:
                timings.append(duration)
        images[path.stem] = expected
        times.append(timings)
    times.append([sum(r) for r in zip(*times)])
    return times, images


def run(directory, samples, paths, compiler=False, optimize=True):
    mode = "compile" if compiler else "assemble"
    flags = ["--compile"] if compiler else []
    if not optimize:
        flags.append("--no-opt")
    print(f"Measuring {mode}, {directory.name}", flush=True)

    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        processes, images = cli(paths, samples, Path(tmp) / "image.bin", compiler, optimize)
    print("Measuring in-process calls...", flush=True)
    raw = subprocess.check_output([BENCH, *flags, str(samples), *paths], text=True)
    rs = [list(map(float, line.split())) for line in raw.splitlines()]
    if len(rs) != len(paths) + 1 or any(len(t) != samples for t in rs):
        raise ValueError("incomplete Rust benchmark results")

    metadata = {
        "mode": mode, "optimize": optimize if compiler else None,
        "inputs": [str(p.relative_to(ROOT)) for p in paths],
        "rust": subprocess.check_output(["rustc", "-V"], text=True).strip(),
        "platform": platform.platform(), "executable_bytes": PEC.stat().st_size,
        "samples": samples, "order": [p.stem for p in paths] + ["all"],
        "library_ns": rs, "cli_ns": processes,
    }
    (directory / "samples.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"{metadata['rust']}, pec {metadata['executable_bytes']} bytes")
    print(f"Medians of {samples} samples. Library in us, CLI in ms")
    print(f"{'Program':18} {'Library':>10} {'CLI':>10}")
    with (directory / "benchmark.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["name", "bytes", "sha256", "rust_us", "rust_cli_ms"])
        for i, name in enumerate(metadata["order"]):
            library_us = statistics.median(rs[i]) / 1000
            cli_ms = statistics.median(processes[i]) / 1e6
            image = images.get(name, b"")
            writer.writerow([name, len(image) or "", hashlib.sha256(image).hexdigest() if image else "",
                             round(library_us, 4), round(cli_ms, 4)])
            print(f"{name:18} {library_us:10.2f} {cli_ms:10.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=9)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compiler", action="store_true", help="measure .pe to binary, including optimization")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    base = ROOT / "test" / "output"
    if args.compiler:
        directory = args.output or base / "benchmark-compiler"
        programs = [ROOT / "examples" / "stdlib" / f"{name}.pe" for name in PROGRAMS]
        run(directory, args.samples, programs, compiler=True)
        # Scheduled drivers bypass structured optimization. Measure handwritten
        # loops separately so fusion, liveness and timing all get exercised.
        loops = [ROOT / "examples" / f"{name}.pe" for name in ("buffer_check", "spi_accumulator", "spi_responder")]
        run(directory / "loops-optimized", args.samples, loops, compiler=True)
        run(directory / "loops-no-opt", args.samples, loops, compiler=True, optimize=False)
    else:
        programs = [RELEASE / "stdlib" / f"{name}.asm" for name in PROGRAMS]
        run(args.output or base / "benchmark-assembler", args.samples, programs)
