#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Small, compositional SAT checks against temporary copies of the actual RTL."""
from pathlib import Path
import subprocess

OUT = Path("test/output/formal")
SRC = Path("src")


def replace_once(src, before, after):
    if src.count(before) != 1:
        raise ValueError("unrecognized RTL structure: " + before)
    return src.replace(before, after)


def prove(name, src, module, sequential=False, cut=(), mutation=None):
    # Read one module. Omitted submodule outputs are unconstrained inputs.
    # The two-step SAT checks compare adjacent arbitrary states, not just
    # traces from a particular reset or a concrete set of instructions.
    src = src.split("module "+module+" (", 1)[1].split("endmodule", 1)[0]
    body = Path(f"test/formal/{name}.vh").read_text()
    if mutation:
        tag, before, after = mutation
        src = replace_once(src, before, after)
        name += "-" + tag
    path = OUT / f"{name}.v"
    path.write_text("module "+module+" ("+src+"\n"+body+"\nendmodule\n")
    script = [f"read_verilog -formal {path}", "proc"]
    for cell in cut:
        script.append("delete t:"+cell)
    if lower:
        script.append("chformal -lower")
    # Preserve arbitrary initial state and cut points. Synthesis optimizations
    # that exploit undefined inputs can otherwise make a property vacuous.
    script += ["memory_map", "opt_clean", "setundef -undriven -anyseq", "opt_clean"]
    steps = "-seq 2 -prove-skip 1" if sequential else "-seq 1"
    script += ["select -assert-any t:$assert",
               f"sat -prove-asserts {steps} -show-ports -dump_vcd {OUT}/{name}.vcd"]
    log = OUT / f"{name}.log"
    with log.open("w") as f:
        status = subprocess.run(["yosys", "-Q", "-p", "; ".join(script)],
                                stdout=f, stderr=subprocess.STDOUT)
    output = log.read_text()
    if mutation:
        if status.returncode == 0 and "model found: FAIL!" in output:
            print(name, "counterexample found", flush=True)
            return
        raise SystemExit(f"Missing counterexample for {name}. Inspect {log}")
    if status.returncode or "SUCCESS!" not in output or " when 1'0." in output:
        raise SystemExit(f"{name} failed. See {log}\n" + log.read_text()[-1100:])
    print(name, "PASS", flush=True)


def echo():
    # Exhaust the failed-receive statuses of the real compiled responder.
    # Row 1 receives, row 2 branches to listen on all nonzero results.
    data = Path("target/release/stdlib/ether_echo.bin").read_bytes()
    from struct import iter_unpack
    rows = [r for r, in iter_unpack(">Q", data)]
    listen, branch = rows[1:3]
    assert listen >> 56 == 2 and listen & 0x1ffe == 0x1f5e
    assert branch >> 56 == 3 and (branch >> 48) & 255 == 1
    assert (branch >> 44) & 15 == 5 and branch & 0xfffffff == 0
    mask, value = (branch >> 36) & 255, (branch >> 28) & 255
    for status in range(256):
        assert (((status ^ value) & mask) == 0) == (status == 0)
    print("ether_echo status dispatch PASS (256/256)")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    lower = "-lower" in subprocess.check_output(["yosys", "-Q", "-p", "help chformal"], text=True)
    source = (SRC / "protocol_channel.v").read_text()
    # Ideal gate semantics at a rising edge. The ring control clock always
    # runs on clear, push and pop. All other control edges are no-ops.
    queue = replace_once(source, "always @(posedge store_clk)", "always @(posedge clk) if (store)")
    queue = replace_once(queue, "always @(posedge control_clk)", "always @(posedge clk)")
    gates = ("sg13cmos5l_lgcp_1",)
    prove("queue8", queue, "queue8", True, gates)
    channel = source
    for group in ("exec", "watchdog", "context"):
        clock = f"always @(posedge {group}_clk)"
        if clock not in channel or f".GATE({group}_enable)" not in channel:
            raise ValueError("unexpected clock enable: " + group)
        channel = channel.replace(clock, f"always @(posedge clk) if ({group}_enable)")
    lane_cut = (*gates, "queue8", "sg13cmos5l_mux2_2", "RM_IHPSG13_1P_256x32_c2_bm_bist",
                "packet_engine", "serial_transfer", "pulse_capture")
    prove("channel", channel, "protocol_channel", True, lane_cut)
    top = (SRC / "project.v").read_text()
    for i, j in ((0, 1), (1, 0)):
        assert (f".route_pop(move{i}{j}), .route_push(move{j}{i}), .route_data(rx{j})"
                in top.split(f"protocol_channel lane{i} (")[1].split(");")[0])
    prove("routes", top, "tt_um_varrahan_protocol_emulator", cut=(*gates, "protocol_channel"))
    packet = (SRC / "packet_engine.v").read_text()
    prove("packet", packet, "packet_engine", cut=gates)
    echo()
    # Negative controls modify only scratch copies and must yield actual SAT
    # counterexamples. A syntax error or solver failure is not a detection.
    prove("queue8", queue, "queue8", True, gates, ("order", "front <= data[rd]", "front <= data[wr]"))
    for mutation in [
        ("deadline", "wire timeout = remaining == 1;", "wire timeout = remaining == 0;"),
        ("wake", "arg[15:12] | arg[11:8]", "arg[11:8]"),
        ("release", "pc <= handler;\n                local_oe <= 0;",
         "pc <= handler;\n                local_oe <= 1;"),
    ]:
        prove("channel", channel, "protocol_channel", True, lane_cut, mutation)
    prove("routes", top, "tt_um_varrahan_protocol_emulator", cut=(*gates, "protocol_channel"),
          mutation=("full", "rx_valid[0] && !tx_full[1]", "rx_valid[0]"))
    prove("packet", packet, "packet_engine", cut=gates,
          mutation=("crc", "crc_width!=0 && crc!=expected", "1'b0"))
