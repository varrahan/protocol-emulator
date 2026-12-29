# SPDX-License-Identifier: Apache-2.0
"""Check every IHP clock gate at each extracted corner, including gating hold."""
import csv
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from .hold_eco import GUARD_NS
    from .clock_trim import read_tree
else:
    from hold_eco import GUARD_NS
    from clock_trim import read_tree


def at_corner(table, corner):
    path, = [f for k, paths in table.items() if fnmatch.fnmatchcase(corner, k) for f in paths]
    return path


PACKET_FIELDS = ("poly", "seed", "complement", "residue")


def clock_sources(text):
    """Trace clock connections through CTS buffers to the nearest IHP gate."""
    gate_inputs = {}
    drivers, gates, flops = {}, {}, []
    inverted = set()
    for cell, name, body in re.findall(
            r"\bsg13cmos5l_(lgcp_1|buf_\d+|inv_\d+|dfrbpq_\d+)\s+(\S+)\s*\(([^;]+)\);",
            text.replace("\\", "")):
        pins = dict(re.findall(r"\.(\w+)\(\s*(\S+?)\s*\)", body))
        if cell.startswith("buf_"):
            if "X" in pins:  # Dummy CTS loads have no output.
                drivers[pins["X"]] = pins["A"]
        elif cell.startswith("inv_"):
            if "Y" in pins:
                drivers[pins["Y"]] = pins["A"]
                inverted.add(pins["Y"])
        elif cell == "lgcp_1":
            gates[pins["GCLK"]] = name
            if "CLK" in pins:
                gate_inputs[name] = pins["CLK"]
        else:
            flops.append((pins["CLK"], pins["Q"]))

    def source(clk, q=""):
        seen = set()
        while clk in drivers:
            if clk in seen:
                raise ValueError(f"Clock buffer loop at {clk}")
            seen.add(clk)
            clk = drivers[clk]
        falling = q.endswith((".stream.sni_data", ".stream.sni_enable"))
        if len(seen & inverted) % 2 != falling:
            raise ValueError(f"Wrong clock edge for {q or 'clock gate'}")
        return gates.get(clk, "")

    return ({q: source(clk, q) for clk, q in flops},
            {gate: source(clk) for gate, clk in gate_inputs.items()})


def check_interface_clocks(flops, parents):
    """The two input synchronizers must run even when both lanes sleep."""
    sync = {f"{bus}[{i}]" for bus in ("host_meta", "host_sync", "pin_meta", "pin_sync")
            for i in range(8)}
    if {q for q, gate in flops.items() if not gate} != sync:
        raise ValueError("Unexpected always-on synchronizer clocks")
    if parents.get("core_gate") != "" or parents.get("interface_gate") != "core_gate":
        raise ValueError("Unexpected interface clock parent")
    if {q for q, gate in flops.items() if gate == "core_gate"} != {"waiting"}:
        raise ValueError("Only the wait grant may bypass the interface gate")
    # Output buffers can rename ACK, ERROR and the four reply bits.
    history = {f"lane{lane}.capture.prev[{i}]" for lane in range(2) for i in range(4)}
    interface = {q for q, gate in flops.items() if gate == "interface_gate"}
    masks = {f"wake{lane}[{i}]" for lane in range(2) for i in range(4)}
    if len(interface) != 25 or not history | masks | {"selected"} <= interface:
        raise ValueError(f"Unexpected interface clock sinks: {sorted(interface)}")
    print("Verified 32 always-on synchronizers, one core wait grant and 25 gated interface flops")


def check_packet_clocks(flops, parents):
    """Each field must have an independent 32-bit gate under its packet clock."""
    expected = {}
    for lane in range(2):
        for field in PACKET_FIELDS:
            prefix = f"lane{lane}.stream.{field}"
            gate = prefix + "_gate"
            if parents.get(gate) != f"lane{lane}.packet_gate":
                raise ValueError(f"Wrong parent clock for {gate}")
            expected.update({f"{prefix}[{bit}]": gate for bit in range(32)})
    gates = set(expected.values())
    actual = {q: gate for q, gate in flops.items() if gate in gates}
    if actual != expected:
        mismatch = sorted(q for q in actual.keys() | expected.keys()
                          if actual.get(q) != expected.get(q))
        raise ValueError(f"Unexpected packet configuration clock on {mismatch[:4]}")
    print(f"Verified {len(actual)} packet configuration flops, 32 per field gate")


# Names in the flat netlist. Synthesis aliases period[7:1] to half_period
# and encodes phase one-hot. The SRAM address and packet results are ports.
PACKET_BANKS = {
    "setup": {"stream.op": 4, "stream.flag": 1, "stream.arg": 43, "stream.source": 8,
              "resume_pc": 8, "stream.mode": 2, "stream.framed": 1, "stream.msb": 1,
              "stream.invert_line": 1, "stream.sync_enable": 1, "stream.collision_check": 1,
              "stream.run_limit": 3, "stream.period[0]": 1, "stream.half_period": 7,
              "stream.delimiter": 8, "stream.turn": 8, "stream.width": 6},
    "bytes": {"packet_addr": 11, "stream.left": 11, "stream.lane": 3, "stream.literal": 32,
              "stream.pending": 8, "stream.rx_byte": 8},
    "report": {"packet_result": 8, "packet_status": 4, "packet_size": 11, "stream.valid": 1,
               "stream.received_base": 11, "stream.received_pid": 8,
               "stream.zero_time": 8, "stream.cooldown": 8},
    "symbol": {"stream.phase": 6, "stream.prefix_left": 3, "stream.pid": 8, "stream.ones": 3,
               "stream.shift": 8, "stream.bitno": 3, "stream.trailer": 6, "stream.crc": 32,
               "stream.gaps": 7},
}


def packet_registers():
    """Expected Q to gate map, including registers that stay on the parent."""
    result = {}
    banks = {**PACKET_BANKS, "count": {"stream.total": 11},
             "parent": {"stream.state": 5, "stream.level": 1, "stream.ticks": 8,
                        "stream.sni_enable": 1, "stream.sni_data": 1,
                        "stream.launched": 1, "stream.late": 1, "stream.problem": 4,
                        "stream.queued": 1, "stream.read_pipe": 1, "stream.rx_write": 1}}
    for i in range(2):
        for bank, words in banks.items():
            gate = "packet_gate" if bank == "parent" else f"stream.{bank}_gate"
            for name, width in words.items():
                first = 13 if name == "stream.arg" else 0
                for bit in range(first, first + width):
                    suffix = f"[{bit}]" if width > 1 else ""
                    result[f"lane{i}.{name}{suffix}"] = f"lane{i}.{gate}"
    return result


def check_packet_banks(flops, parents):
    expected = packet_registers()
    gates = set(expected.values())
    for gate in gates:
        lane, local = gate.split(".", 1)
        parent = "core_gate" if local == "packet_gate" else f"{lane}.packet_gate"
        if parents.get(gate) != parent:
            raise ValueError(f"Wrong parent clock for {gate}")
    actual = {q: source for q, source in flops.items() if source in gates}
    bad = sorted(q for q in actual.keys() | expected.keys() if actual.get(q) != expected.get(q))
    if bad:
        raise ValueError(f"Unexpected packet bank clock on {len(bad)} flops: {bad[:4]}")
    print(f"Verified {len(expected)} packet flops across parent, count and four write banks per lane")


def check_bank_clocks(flops, banks):
    """Check the storage gate for each FIFO bit."""
    observed = {q: gate for q, gate in flops.items() if gate.endswith(".store_gate")}
    expected = {}
    for lane in range(2):
        for q in ("txq", "rxq"):
            queue = f"lane{lane}.{q}"
            for addr in range(8):
                bank, word = divmod(addr, 8 // banks)
                group = queue if banks == 1 else f"{queue}.bank[{bank}]"
                byte = f"{queue}.data[{addr}]" if banks == 1 else f"{group}.word[{word}].value"
                for bit in range(8):
                    expected[f"{byte}[{bit}]"] = f"{group}.store_gate"
    if observed != expected:
        errors = sorted(k for k in expected.keys() | observed.keys()
                        if expected.get(k) != observed.get(k))
        raise ValueError(f"Unexpected FIFO clock connection on {len(errors)} flops: {errors[:4]}")
    print(f"Verified {len(expected)} FIFO flops, {64 // banks} per storage gate")


def check_sram_clocks(tree):
    """Require a dedicated gate under the common core gate for every half."""
    def driver(n):
        parent = tree[n][1]
        seen = {n}
        while parent in tree and tree[parent][0].startswith("buf_"):
            if parent in seen:
                raise ValueError(f"SRAM clock loop at {parent}")
            seen.add(parent)
            parent = tree[parent][1]
        return parent

    banks = {f"lane{i}.sram_{side}" for i in range(2) for side in ("lo", "hi")}
    if {n for n, (master, _, _) in tree.items() if master.startswith("1P_")} != banks:
        raise ValueError("Expected two physical banks on each lane")
    for bank in sorted(banks):
        gate = bank + "_gate"
        if (tree[bank][0] != "1P_256x32_c2_bm_bist" or driver(bank) != gate or
                gate not in tree or tree[gate][0] != "lgcp_1" or driver(gate) != "core_gate"):
            raise ValueError(f"Wrong SRAM clock or master on {bank}")
    sources = {n + "_gate" for n in banks}
    for name, (cell, _, _) in tree.items():
        if cell.startswith(("lgcp_", "dfrbpq_")) and driver(name) in sources:
            raise ValueError(f"Unexpected SRAM clock consumer {name}")
    print("Verified four independent SRAM bank gates under the shared core clock")


def fifo_banks(config):
    """Read the requested storage layout independently of the routed gates."""
    channel, = [Path(p) for p in config["VERILOG_FILES"] if Path(p).name == "protocol_channel.v"]
    settings = re.findall(r"^\s*`define\s+FIFO_BANKS\b\s*(\S*)", channel.read_text(), re.M)
    settings.extend(d.partition("=")[2] for d in config.get("VERILOG_DEFINES") or []
                    if d.partition("=")[0] == "FIFO_BANKS")
    if not settings:
        return 1
    if len(settings) != 1 or settings[0] not in ("2", "4"):
        raise ValueError(f"Invalid FIFO_BANKS setting {settings}")
    return int(settings[0])


def check_removed_pins(text, owners):
    """Recheck each removal on the final SPEF, including shared fanout."""
    margins = {pin: float(s) for pin, s in re.findall(r"^HOLD_MARGIN (\S+) (\S+)$", text, re.M)}
    if not owners or owners.keys() != margins.keys():
        raise ValueError("Incomplete extracted hold destination report")
    # The fanout walk also returns antenna loads and unused gate outputs.
    # Every removal still needs a timed endpoint. Never skip a register,
    # memory or clock enable with a missing timing check.
    timed = {}
    for pin, slack in margins.items():
        if slack == math.inf and (pin.startswith("ANTENNA_") or pin.endswith(("/X", "/Y"))):
            continue
        if not math.isfinite(slack) or slack < GUARD_NS:
            raise ValueError(f"{owners[pin]} at {pin} missed the hold guard ({slack} ns)")
        timed[pin] = slack
    if {owners[p] for p in timed} != set(owners.values()):
        raise ValueError("Removal has no timed destination")
    return len(timed), min(timed.values())


# Extracted 6 x 4 margins in ns from b98fc7d. Keep enable and FIFO
# checks separate from global worst slack.
# Columns are enable, RX0 -> TX1, RX1 -> TX0.
HOLD_FLOORS = {
    "nom_fast_1p32V_m40C": (0.192550, 0.405211, 0.597566),
    "nom_typ_1p20V_25C": (0.482928, 0.769633, 0.988274),
    "nom_slow_1p08V_125C": (1.053978, 1.398907, 1.735201),
}
SETUP_FLOORS = {
    "nom_fast_1p32V_m40C": (10.391726, 14.352555, 14.650660),
    "nom_typ_1p20V_25C": (7.543648, 13.293819, 13.751575),
    "nom_slow_1p08V_125C": (1.977273, 11.446119, 12.175217),
}


def fifo_paths(tree):
    """Identify both registered RX fronts and all reachable TX data pins."""
    regs = {q: n for n, (cell, _, q) in tree.items() if q and cell.startswith("dfrbpq_")}
    groups = {}
    for lane in range(2):
        peer = 1 - lane
        launch = set()
        for bit in range(8):
            # The two names describe the same routed byte after flattening.
            aliases = (f"lane{lane}.rx_mail[{bit}]", f"lane{peer}.route_data[{bit}]")
            cell, = [regs[q] for q in aliases if q in regs]
            launch.add(cell)
        capture = {regs[f"lane{peer}.txq.data[{row}][{bit}]"]
                   for row in range(8) for bit in range(8)}
        capture.update(regs[f"lane{peer}.stream.tx_head[{bit}]"] for bit in range(8))
        if len(launch) != 8 or len(capture) != 72:
            raise ValueError("Incomplete FIFO register set")
        groups[f"RX{lane}-TX{peer}"] = (launch, capture)
    return groups


def fifo_pin_list(groups):
    return "\n".join(
        direction + " {" + " ".join(n + "/CLK" for n in sorted(launch)) + "} {"
        + " ".join(n + "/D" for n in sorted(capture)) + "}"
        for direction, (launch, capture) in groups.items())


def check_path_margins(corner, kind, gate_min, groups, reports):
    check, limits = {"min": ("hold", HOLD_FLOORS), "max": ("setup", SETUP_FLOORS)}[kind]
    gate_floor, *floors = limits[corner]
    failures = []
    if not math.isfinite(gate_min) or gate_min < gate_floor:
        failures.append(f"{corner} enable {check} {gate_min} ns below {gate_floor} ns")
    if list(groups) != ["RX0-TX1", "RX1-TX0"] or len(reports) != len(groups):
        raise ValueError(f"Missing FIFO {check} report")
    for (direction, (launch, capture)), floor, report in zip(groups.items(), floors, reports):
        label, body = report.split("\n", 1)
        starts = re.findall(r"^Startpoint: (\S+)", body, re.M)
        ends = re.findall(r"^Endpoint: (\S+)", body, re.M)
        slacks = [float(v) for v in re.findall(r"([-\d.]+)\s+slack \(MET\)", body)]
        if (label != direction or set(starts) != launch or set(ends) != capture
                or len(starts) != len(ends) or len(ends) != len(capture)
                or len(slacks) != len(capture) or body.count(f"Path Type: {kind}") != len(capture)):
            raise ValueError(f"{corner} incomplete {direction} {check} coverage")
        worst = min(slacks)
        if not math.isfinite(worst) or worst < floor:
            failures.append(f"{corner} {direction} {check} {worst} ns below {floor} ns")
        print(f"{corner} {direction} {len(slacks)} FIFO destinations, min {check} {worst:.6f} ns")
    if failures:
        raise ValueError("\n".join(failures))


def check(run):
    run = run.resolve()
    config = json.loads((run / "resolved.json").read_text())
    sram, = config["MACROS"].values()
    netlist, = (run / "final/nl").glob("*.nl.v")
    parasitics, = (run / "final/spef/nom").glob("*.spef")
    sta, = run.glob("*-openroad-stapostpnr")
    text = netlist.read_text()
    gates = set(re.findall(r"\bsg13cmos5l_lgcp_1\s+\\?(\S+)\s+\(", text))
    required = {f"lane{n}.{gate}" for n in range(2) for gate in (
        "loader_gate", "context_gate", "exec_gate", "timing_gate",
        "watchdog_gate", "packet_gate", "stream.count_gate", "sram_lo_gate", "sram_hi_gate",
    )}
    required.update(f"lane{n}.stream.{field}_gate" for n in range(2) for field in (*PACKET_FIELDS, *PACKET_BANKS))
    banks = fifo_banks(config)
    for lane in range(2):
        for q in ("txq", "rxq"):
            queue = f"lane{lane}.{q}"
            if banks == 1:
                required.add(f"{queue}.store_gate")
            else:
                required.update(f"{queue}.bank[{i}].store_gate" for i in range(banks))
    required.update(("core_gate", "interface_gate"))
    if gates != required:
        raise SystemExit(f"Integrated clock gate mismatch {sorted(required ^ gates)}")
    flops, parents = clock_sources(text)
    check_interface_clocks(flops, parents)
    tree = read_tree(text)
    check_sram_clocks(tree)
    groups = fifo_paths(tree)
    fifo_pins = fifo_pin_list(groups)
    check_bank_clocks(flops, banks)
    check_packet_clocks(flops, parents)
    check_packet_banks(flops, parents)
    step, = run.glob("*-project-prunehold")
    with (step / "destinations.csv").open() as f:
        owners = {r["destination"]: r["cell"] for r in csv.DictReader(f)}
    out = run / "clock-checks"
    out.mkdir(exist_ok=True)
    failures = []
    for corner in config["STA_CORNERS"]:
        env = dict(os.environ, NETLIST=str(netlist), PARASITICS=str(parasitics),
                   CONSTRAINTS=str(sta / corner / "resolved.sdc"),
                   CELLS=at_corner(config["CELL_LIBS"], corner),
                   MEMORY=at_corner(sram["lib"], corner))
        env["HOLD_ENDPOINTS"] = "\n".join(owners)
        env["FIFO_PATHS"] = fifo_pins
        report = out / (corner + ".rpt")
        with report.open("w") as log:
            subprocess.run(["bash", "scripts/eda.sh", "sta", "-no_init", "-exit",
                            "scripts/clock_checks.tcl"], env=env, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        text = report.read_text()
        if "VIOLATED" in text or "Error:" in text:
            raise SystemExit(f"Clock checks failed in {report}")
        match = re.search(r"^worst slack min ([-.\d]+)$", text, re.M)
        if not match or float(match[1]) < GUARD_NS:
            raise SystemExit(f"Design-wide hold slack below {GUARD_NS} ns or missing in {report}")
        print(f"{corner} design-wide hold slack {match[1]} ns")
        text, setup = text.split("FIFO_SETUP_BEGIN\n")
        text, *hold_reports = text.split("FIFO_HOLD ")
        setup_reports = setup.split("FIFO_SETUP ")[1:]
        count, worst = check_removed_pins(text, owners)
        print(f"{corner} {count} timed destinations after pruning, min {worst*1000:.3f} ps")
        for edge in ("rise", "fall"):
            spread = re.search(
                rf"^{edge} -> {edge}\n.*?^\s*([0-9.]+)\s+([0-9.]+) latency\n\s*([0-9.]+) skew$",
                text, re.M | re.S,
            )
            if not spread:
                raise SystemExit(f"Missing {edge} clock latency in {report}")
            early, late, skew = map(float, spread.groups())
            if not math.isclose(late - early, skew, abs_tol=2e-6):
                raise SystemExit(f"Inconsistent {edge} clock latency in {report}")
            print(f"{corner} {edge} sink spread {skew:.6f} ns ({early:.6f} to {late:.6f} ns)")
        paths = {"min": {}, "max": {}}
        for block in text.split("Endpoint: ")[1:]:
            name = block.split()[0]
            if "clock gating-check" not in block:
                raise SystemExit(f"{name} is missing gating checks")
            kind = re.search(r"Path Type: (min|max)", block)[1]
            value = float(re.search(r"([-0-9.]+)\s+slack \(MET\)", block)[1])
            if not math.isfinite(value) or value < 0:
                raise SystemExit(f"Bad gate slack in {report}")
            paths[kind][name] = value
        for kind, endpoints in paths.items():
            if set(endpoints) != gates:
                raise SystemExit(f"{corner} {kind} gate mismatch {set(endpoints) ^ gates}")
            print(f"{corner} {len(gates)} gates, worst {kind} slack {min(endpoints.values()):.4f} ns")
        for kind, reports in (("min", hold_reports), ("max", setup_reports)):
            try:
                check_path_margins(corner, kind, min(paths[kind].values()), groups, reports)
            except ValueError as error:
                failures.append(str(error))
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    check(Path(os.environ.get("RUN", "runs/wokwi")))
