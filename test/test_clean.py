# SPDX-License-Identifier: Apache-2.0
"""Exercise the real make target only in disposable checkouts."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "checkout"
    source = Path(__file__).resolve().parents[1]
    (root / "scripts").mkdir(parents=True)
    for name in ("Makefile", ".gitignore", "scripts/clean.py"):
        shutil.copyfile(source / name, root / name)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def touch(root, *names):
    for name in names:
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(name)


def clean(root, *args, success=True):
    env = os.environ.copy()
    for key in ("MAKEFLAGS", "MAKEOVERRIDES", "MFLAGS", "CLEAN_DAYS", "DRY_RUN"):
        env.pop(key, None)
    result = subprocess.run(["make", "clean", *args], cwd=root, env=env, text=True,
                            capture_output=True, timeout=20)
    assert (result.returncode == 0) == success, result.stdout + result.stderr
    return result.stdout + result.stderr


def test_preview_cleanup_and_repeat(repo):
    disposable = ["test/tb.fst", "test/tb.vcd", "test/tb.fst.hier", "test/results.xml",
                  "test/sim_build/rtl/sim.vvp", "test/gate_level_netlist.v",
                  "test/output/fifo.vvp", "scripts/__pycache__/module.pyc",
                  ".pytest_cache/v/cache/nodeids", "target/debug/deps/old"]
    protected = ["test/golden/example.bin", "test/golden/SHA256SUMS", "test/programs/user.pe",
                 "target/release/pec", "target/release/stdlib/spi.bin", "runs/wokwi/final/chip.gds",
                 "tt_submission/chip.gds", "src/config_merged.json", "test/output/experiment/run.py",
                 "test/output/sni-launch/sdf/slow/timed.v", "test/output/release.zip",
                 ".tools/r5-build/verify.log", ".tools/rust-local/usr/bin/cargo", "pdk/cells.v",
                 ".venv/bin/python", ".venv-precheck/bin/python", "tt/precheck/reports/results.xml"]
    touch(repo, *disposable, *protected)
    assert "Would remove test/sim_build" in clean(repo, "DRY_RUN=1")
    assert all((repo / p).exists() for p in disposable)
    clean(repo, "CLEAN_DAYS=0")
    assert all(not (repo / p).exists() for p in disposable)
    assert all((repo / p).read_text() == p for p in protected)
    assert "Nothing to clean" in clean(repo)


def test_retention_checks_the_whole_report(repo):
    touch(repo, "test/output/old.log", "test/output/holds/hold_cells.csv",
          "test/output/power/recent.rpt", "test/output/latest.xml")
    old = time.time() - 8 * 86400
    for name in ("old.log", "holds/hold_cells.csv", "holds", "power"):
        os.utime(repo / "test/output" / name, (old, old))
    clean(repo)
    out = repo / "test/output"
    assert not (out / "holds").exists() and not (out / "old.log").exists()
    assert (out / "power/recent.rpt").exists() and (out / "latest.xml").exists()
    clean(repo, "CLEAN_DAYS=0")
    assert not (out / "power").exists() and not (out / "latest.xml").exists()


def test_links_tracked_files_and_nested_repositories(repo):
    touch(repo, "test/golden/debug/image.bin", "test/output/power/keep.rpt",
          "test/output/holds/.git/HEAD", "test/sim_build/rtl/sim.vvp",
          "test/results.xml/notes.txt", "test/output/old.log/notes.txt",
          "test/output/sram-audit/full/local.py", "test/output/sram-audit/full/data.log")
    subprocess.run(["git", "add", "-f", "test/output/power/keep.rpt"], cwd=repo, check=True)
    (repo / "target").symlink_to("test/golden")
    (repo / "test/tb.fst").symlink_to("golden/debug/image.bin")
    (repo / "test/sim_build/link").symlink_to("../golden")
    clean(repo, "CLEAN_DAYS=0")
    assert (repo / "test/tb.fst").is_symlink()
    assert (repo / "test/sim_build/link/debug/image.bin").is_file()
    assert (repo / "test/output/power/keep.rpt").is_file()
    assert (repo / "test/output/holds/.git/HEAD").is_file()
    assert (repo / "test/results.xml/notes.txt").exists()
    assert (repo / "test/output/old.log/notes.txt").exists()
    assert (repo / "test/output/sram-audit/full/local.py").exists()
    assert (repo / "test/output/sram-audit/full/data.log").exists()


def test_busy_checkout_prevents_partial_cleanup(repo):
    touch(repo, "test/results.xml", "test/sim_build/rtl/sim.vvp")
    # A build between steps need not have any output files open.
    with subprocess.Popen([sys.executable, "-c", "input()"], cwd=repo,
                          stdin=subprocess.PIPE, text=True) as build:
        try:
            assert "blocked" in clean(repo, success=False)
        finally:
            build.communicate("\n")
    with (repo / "test/sim_build/rtl/sim.vvp").open():
        assert "blocked" in clean(repo, success=False)
    assert (repo / "test/results.xml").exists()
    clean(repo)
    assert not (repo / "test/sim_build").exists()


def test_invalid_options_and_mixed_goals_do_nothing(repo):
    touch(repo, "test/results.xml")
    clean(repo, "CLEAN_DAYS=-1", success=False)
    clean(repo, "-j2", "programs", success=False)
    assert (repo / "test/results.xml").exists()
