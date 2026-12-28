# SPDX-License-Identifier: Apache-2.0
from io import StringIO
from pathlib import Path

import pytest

from pec import assemble, golden
from tools.debugger import Debugger, Image, Shell, Stimulus, main
from tools.simulator import Simulator


EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"


def tree_image(tmp_path, root):
    source = tmp_path / "tree.pe"
    source.write_text(f"protocol Test {{ clock 60MHz; tree {root} }}")
    return Image(source)


def test_tree_short_circuit_and_root_result(tmp_path):
    image = tree_image(tmp_path, """
        fallback {
            sequence {
                condition "pins:---1";
                action "set_count 1";
                condition "pins:--1-";
            }
            sequence {
                condition "pins:-1--";
                action "set_count 2";
            }
        }
    """)
    for pins in range(8):
        sim = Simulator(image.data, pins=pins)
        for _ in range(6):
            if not sim.running:
                break
            sim.step()
        first = pins & 3 == 3
        recovered = not first and bool(pins & 4)
        terminal = "bt_success" if first or recovered else "bt_failure"
        assert sim.done and sim.pc == image.labels[terminal]
        assert sim.count == (2 if recovered else pins & 1)


def test_tree_wait_retains_progress_and_commits_once(tmp_path):
    image = tree_image(tmp_path, """
        sequence {
            action "pull when=tx";
            wait "pins:---1:---0";
            action "push when=after:3 sample=msb:P0 pins=--0-";
        }
    """)
    sim = Simulator(image.data, tx=[0x55, 0xaa])
    assert sim.step().tx == 0x55
    assert [sim.step(pin).event for pin in (0, 0, 1, 1, 1)] == ["wait"] * 4 + ["hit"]
    for _ in range(2):
        snap = sim.step()
        assert snap.oe == snap.rx_used == 0
    snap = sim.step()
    assert snap.oe == 2 and snap.rx_used == snap.tx_used == 1
    assert sim.receive() == 1 and sim.step().done


@pytest.mark.parametrize("clocks,peer,count,cause", [
    (3, True, 0, 0),    # successful disarm before expiry
    (3, False, 1, 0),   # ordinary failure also disarms
    (2, True, 1, 2),    # expiry wins on the disarm clock
    (1, True, 1, 2),    # expiry wins on the condition itself
])
def test_tree_deadline_and_disarm(tmp_path, clocks, peer, count, cause):
    image = tree_image(tmp_path, f"""
        sequence {{
            fallback {{
                timeout {clocks}cycles condition "peer";
                action "set_count 1";
            }}
            wait "after:5";
        }}
    """)
    sim = Simulator(image.data)
    for _ in range(10):
        if not sim.running:
            break
        sim.step(peer=peer)
    assert sim.done and sim.pc == image.labels["bt_success"]
    assert (sim.count, sim.cause, sim.remaining) == (count, cause, 0)


@pytest.mark.parametrize("suffix", ["pe", "asm", "bin"])
def test_spi_images(suffix, tmp_path):
    path = EXAMPLES_DIR / f"spi_responder.{suffix}"
    if suffix == "bin":
        path = tmp_path / path.name
        path.write_bytes(golden("spi_responder"))
    image = Image(path)
    assert image.data == golden("spi_responder")
    plan = Stimulus.spi(image, [0xa0, 0xa1, 0xa2, 0xa3, 0xb3, 0], 6)
    db = Debugger(image, plan)
    db.advance()
    assert [f["reply"] for f in plan.decode(db.trace)] == [0x3c, 0xa5, 0xc3, 0x5a, 0xff, 0xff]
    assert db.sim.running and db.sim.oe == 0 and db.sim.cause == 1


def test_native_debug_info(tmp_path):
    image = Image(EXAMPLES_DIR / "spi_responder.asm")
    assert image.labels["table"] == 8
    assert image.listing[8][1:] == ["respond 0x3c", "respond 0x3c"]
    assert image.listing[6][1:] == ["halt  ; alignment", ".align 4"]
    source = tmp_path / "remapped.pe"
    source.write_text("protocol Demo { clock 24MHz; use uart.tx(pin=P3, baud=1000000); }")
    image = Image(source)
    assert image.hz == 24_000_000 and image.pins == {"TX": 3}
    assert all(line == 1 for line, _, _ in image.listing)
    source.write_text("protocol Bad {\n  clock nope;\n}")
    with pytest.raises(ValueError, match=r"pec: .*remapped.pe:2:"):
        Image(source)


def test_raw_image_does_not_require_pec(monkeypatch, tmp_path):
    monkeypatch.setattr("tools.debugger.PEC", tmp_path / "missing")
    raw = tmp_path / "responder.bin"
    raw.write_bytes(golden("spi_responder"))
    assert Image(raw).data == raw.read_bytes()
    for suffix in ("pe", "asm"):
        with pytest.raises(ValueError, match="make toolchain"):
            Image(EXAMPLES_DIR / f"spi_responder.{suffix}")


def test_debugger_steps_breakpoints_and_watch():
    image = Image(EXAMPLES_DIR / "spi_accumulator.pe")
    plan = Stimulus.spi(image, [0x81, 0x7f], 6)
    db = Debugger(image, plan)
    shell = Shell(db)
    shell.stdout = StringIO()
    line = image.listing[3][0]
    shell.onecmd(f"break :{line}")
    shell.onecmd("continue")
    assert db.sim.pc == 3 and not db.sim.busy
    shell.onecmd("step")
    assert db.sim.pc == 3 and db.sim.busy
    shell.onecmd("next")
    assert db.sim.pc == 4 and db.sim.rx == 0x81
    shell.onecmd("watch sum")
    shell.onecmd("continue")
    assert db.reason == "changed sum" and db.value("R0") == 0x81
    shell.onecmd("continue")
    assert db.reason == "breakpoint 3"
    shell.onecmd("continue")
    assert db.value("sum") == 0 and db.reason == "changed sum"
    shell.onecmd("reset")
    assert not db.trace and db.sim.pc == 0 and db.sim.cycle == 0
    assert db.resolve("release") == 0
    with pytest.raises(ValueError):
        db.resolve(":9999")


def test_synchronization_and_atomic_actions():
    sim = Simulator(assemble("""
        wait pins:---1:---0 sample=msb:P0 pins=--1-
        save R2 sample=msb:P0
        cmp R2
        push when=equal
        halt
    """))
    assert [sim.step(1).pins for _ in range(3)] == [0, 0, 1]
    assert (sim.pc, sim.drive, sim.oe) == (1, 2, 2)
    assert sim.step().regs[2] == 3
    assert sim.step().equal
    assert sim.step().rx == 0 and sim.receive() == 3
    assert sim.step().done and sim.oe == 0
    with pytest.raises(RuntimeError):
        sim.step()
    sim.start()
    assert sim.regs == [0] * 4 and sim.running


def test_abort_wins_deadline_and_cancels_push():
    sim = Simulator(assemble("""
        watch abort=---1 on_abort=pin timeout=2 on_timeout=timer
        nop pins=1111
        push
        timer: halt
        pin: halt
    """))
    sim.step(1)
    assert sim.step().oe == 15
    state = sim.step()
    assert (state.event, state.pc, state.oe, state.rx_used) == ("abort", 4, 0, 0)
    sim.start()
    assert [sim.step().event for _ in range(3)] == ["watch", "hit", "timeout"]
    assert sim.pc == 3 and sim.cause == 2


@pytest.mark.parametrize("mode", range(4))
def test_controller_loopback(mode):
    sim = Simulator(golden(f"spi_mode{mode}"), tx=[0xd5, 0x38])
    for tick in range(209):
        sim.step((sim.drive & 2) << 1)
    assert list(sim.rx_fifo) == [0xd5, 0x38]
    assert not sim.tx_fifo and not sim.fault


def test_delayed_sampling_and_stretch():
    sim = Simulator(assemble("""
        transfer first=2 second=4 clock=P0 rx=P1 bits=1 sample_delay=2
        transfer first=3 second=2 source=stretch mode=1 clock=P0 rx=P1 bits=1
        halt
    """))
    for i in range(7):
        state = sim.step(2 if i == 2 else 0)
    assert state.rx == 1 and state.pc == 1
    for _ in range(10):
        state = sim.step(0)
    assert state.pc == 1 and state.busy and not state.oe
    for _ in range(4):
        state = sim.step(1)
    assert state.rx == 2 and state.pc == 2 and state.oe == 1


def test_independent_capture_and_pulse_train():
    tx = Simulator(golden("pulse_tx"), tx=[0xa5])
    rx = Simulator(golden("pulse_meter"))
    for _ in range(100):
        rx.step(tx.drive & 1)
        tx.step()
        if not rx.running:
            break
    assert rx.done and rx.width == 42 and list(rx.rx_fifo) == [42, 0]


def test_fifo_and_bad_branch_faults_do_not_commit():
    for code in ("pull pins=1111 hit=0", "push pins=1111 hit=0"):
        sim = Simulator(assemble(code))
        if code.startswith("push"):
            for _ in range(8):
                sim.step()
        assert sim.step().fault and not sim.oe
    raw = bytes.fromhex("010000000ff00000")
    assert Simulator(raw).step().fault
    with pytest.raises(ValueError):
        Simulator(b"invalid")


def test_buffer_cost_and_sram():
    image = Image(EXAMPLES_DIR / "buffer_check.pe")
    sim = Simulator(image.data)
    trace = [sim.step() for _ in range(41)]
    assert sim.pc == 0 and trace[-1].drive == 2
    assert sim.memory[2040] == sim.memory[2047] == 0xa5
    assert [t.cycle for t in trace if t.drive == 3] == list(range(34, 41))


def test_sram_copy_and_queue_stalls():
    sim = Simulator(assemble("""
        fill_packet address=512 length=2
        drain_packet address=512 length=2
        halt
    """))
    for _ in range(20):
        sim.step()
    assert sim.pc == 0
    sim.send(0xca)
    sim.send(0xfe)
    for _ in range(20):
        if not sim.running:
            break
        sim.step()
    assert sim.done and list(sim.rx_fifo) == [0xca, 0xfe]


def test_packet_wire_traffic_is_explicitly_rejected():
    sim = Simulator(golden("sni_rx"))
    for _ in range(3):
        sim.step()
    with pytest.raises(ValueError, match="RTL packet engine"):
        sim.step()


def test_cli_exports_remapped_pins_and_safe_html(tmp_path, capsys):
    text = (EXAMPLES_DIR / "spi_responder.pe").read_text()
    text = text.replace("P0", "PX").replace("P3", "P0").replace("PX", "P3")
    source = tmp_path / "alternate.pe"
    source.write_text(text.replace("spi.receive(8);", "spi.receive(8); // </script><i>"))
    html = tmp_path / "trace.html"
    vcd = tmp_path / "trace.vcd"
    main([str(source), "--spi", "0xa1", "--html", str(html), "--vcd", str(vcd)])
    assert "0xA1 -> 0xA5" in capsys.readouterr().out
    content = html.read_text(encoding="utf-8")
    assert "/*TRACE_DATA*/" not in content and "</script><i>" not in content
    assert '"reply":165' in content
    dump = vcd.read_text()
    assert "zP2" in dump and "1P2" in dump and "#3600000" in dump
    with pytest.raises(SystemExit):
        main([str(source), "--html", str(source)])


def test_stimulus_peer_and_timeout_limit(tmp_path):
    path = tmp_path / "peer.asm"
    path.write_text("wait peer\nwait pins:---1\nhalt\n")
    stimulus = tmp_path / "pins.txt"
    stimulus.write_text("3 0 # waiting\n4 1 1\n")
    db = Debugger(Image(path), Stimulus.from_file(stimulus, 0))
    db.advance(instruction=True)
    assert db.sim.cycle == 4 and db.sim.pc == 1
    db.advance()
    assert db.sim.done and db.sim.cycle == 7
    db = Debugger(Image(path), Stimulus(), cycles=8)
    db.advance(instruction=True)
    assert db.sim.cycle == 8 and db.reason == "cycle limit"
