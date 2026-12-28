# SPDX-License-Identifier: Apache-2.0
"""Remove only disposable outputs from this Linux/WSL checkout."""
import argparse
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
TEMP_DIRS = (
    ".pytest_cache", "test/.pytest_cache", "__pycache__", "examples/__pycache__",
    "scripts/__pycache__", "test/__pycache__", "tools/__pycache__",
    "target/debug", "target/tmp", "test/sim_build",
)
TEMP_FILES = (
    "target/.rustc_info.json", "test/results.xml", "test/gate_level_netlist.v",
    "test/tb.fst", "test/tb.fst.hier", "test/tb.vcd", "test/output/fifo.vvp",
)
# Other output folders can contain hand-written experiments, reference data,
# submission packages or the SDF inputs for a later simulation.
REPORTS = ("benchmark-assembler", "benchmark-compiler", "holds", "power",
           "sram-audit/full", "sni-core-sta")
REPORT_SUFFIXES = {".csv", ".hex", ".json", ".lib", ".log", ".rpt", ".sim", ".vcd", ".vvp"}
REPORT_INPUTS = {"functional_cells.v", "functional.v", "tb.v", "clock.sdc", "check.tcl",
                 "stock.tcl", "caps.tcl", "prop.tcl", "without-clock-energy.tcl"}


def disposable_tree(path, cutoff):
    # A single recent file, local script or checkout protects the entire report.
    if path.name == ".git" or path.is_symlink() or path.is_mount():
        return False
    if cutoff is not None and path.stat().st_mtime > cutoff:
        return False
    if path.is_dir():
        return all(disposable_tree(child, cutoff) for child in path.iterdir())
    return path.is_file() and (cutoff is None or path.suffix in REPORT_SUFFIXES
                               or path.name in REPORT_INPUTS)


def plan(days):
    tracked = set()
    if (ROOT / ".git").exists():
        names = subprocess.check_output(["git", "--no-optional-locks", "ls-files", "-z"])
        for name in names.split(b"\0"):
            path = ROOT / os.fsdecode(name)
            tracked.update((path, *path.parents))
    def safe(path):
        return path not in tracked and path.resolve() == path

    cutoff = time.time() - days * 86400
    dirs = {ROOT / name: None for name in TEMP_DIRS}
    files = {ROOT / name: None for name in TEMP_FILES}
    out = ROOT / "test/output"
    if out.is_dir() and out.resolve() == out:
        dirs.update({out / name: cutoff for name in REPORTS})
        for path in sorted(out.iterdir()):
            if path.name.endswith((".log", ".xml", ".vcd", ".fst", ".fst.hier", ".vvp")):
                files.setdefault(path, cutoff)

    for path, limit in dirs.items():
        if path.is_dir() and safe(path) and disposable_tree(path, limit):
            yield path
    for path, limit in files.items():
        if path.is_file() and safe(path) and (limit is None or path.stat().st_mtime <= limit):
            yield path


def busy(paths):
    """Catch running builds between steps as well as open outputs of standalone tools."""
    for proc in Path("/proc").glob("[0-9]*"):
        if int(proc.name) in (os.getpid(), os.getppid()):
            continue
        try:
            cwd = (proc / "cwd").readlink()
            name = (proc / "comm").read_text().strip()
            if cwd.is_relative_to(ROOT) and name.startswith((
                "make", "gmake", "cargo", "rustc", "python", "pytest", "pec",
                "vvp", "iverilog", "verilator", "yosys", "librelane", "openroad",
                ".openroad", "sta", "bwrap",
            )):
                return f"{name} (PID {proc.name}) in {cwd}"
            for link in (proc / "cwd", proc / "exe", *(proc / "fd").iterdir()):
                try:
                    target = link.readlink()
                except FileNotFoundError:
                    continue
                if target.is_relative_to(ROOT) and any(target.is_relative_to(p) for p in paths):
                    return f"{name} (PID {proc.name}) using {target}"
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            # Processes may have exited or belong to another user.
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--days", type=int, default=os.environ.get("CLEAN_DAYS", "7"))
    args = parser.parse_args()
    if args.days < 0:
        parser.error("CLEAN_DAYS must be nonnegative")
    if Path.cwd() != ROOT or not Path("/proc/self/fd").is_dir():
        parser.error("run make clean in the project root on Linux or WSL")

    # New make invocations wait on this same directory. No lock file is left behind.
    lock = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        paths = list(plan(args.days))
        if not paths:
            print("Nothing to clean.")
            return
        job = busy(paths)
        if job:
            print(f"Cleanup blocked by {job}. No files removed.")
            if not args.dry_run:
                raise SystemExit(1)
        for path in paths:
            if args.dry_run:
                print("Would remove", path.relative_to(ROOT))
            elif path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        if not args.dry_run:
            print(f"Removed {len(paths)} generated files or directories.")
    finally:
        os.close(lock)


if __name__ == "__main__":
    main()
