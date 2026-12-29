#!/usr/bin/env python3
"""Run functional gates only when the archived netlist matches the RTL manifest."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile


def main():
    out = Path("test/output")
    out.mkdir(exist_ok=True)
    dest = out / "archived-gates.v"
    with ZipFile(sys.argv[1]) as z:
        manifest = dict(reversed(line.split()) for line in z.read("checks/rtl.sha256").decode().splitlines())
        for name in ("project", "protocol_channel", "packet_engine", "serial_transfer", "pulse_capture", "sram_bb"):
            path = Path("src") / (name + ".v")
            if hashlib.sha256(path.read_bytes()).hexdigest() != manifest[str(path)]:
                raise SystemExit(f"{path} differs from archived build")
        name = "tt_submission/tt_um_varrahan_protocol_emulator.v"
        payload = z.read(name)
        digest = hashlib.sha256(payload).hexdigest()
        if not any(line.split() == [digest, name] for line in z.read("SHA256SUMS").decode().splitlines()):
            raise SystemExit("Archived netlist digest mismatch")
        dest.write_bytes(payload)
    print("Matched six RTL files. Netlist", digest, flush=True)
    env = dict(os.environ, PDK_ROOT=str(Path("pdk").resolve()), PDK="ihp-sg13cmos5l")
    subprocess.run(["make", "-C", "test", "-B", "GATES=yes", "PROGRAMS_READY=1",
                    "GATE_NETLIST="+str(dest.resolve()), "SIM_BUILD=sim_build/archived",
                    "COCOTB_RESULTS_FILE=output/archived.xml"], env=env, check=True)
    subprocess.run([sys.executable, "-m", "cocotb_tools.check_results", "test/output/archived.xml"], check=True)


if __name__ == "__main__":
    main()
