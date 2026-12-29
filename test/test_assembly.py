# SPDX-License-Identifier: Apache-2.0
"""Exercise pec assembly, listings, diagnostics and the default build images."""
import hashlib
import random
import subprocess

import pytest

from pec import GOLDEN, PEC, PROGRAMS, ROOT, assemble, golden


SPI = ROOT / "examples" / "spi_responder.asm"


def test_spi_responder():
    assert assemble(SPI.read_text()) == golden("spi_responder")


@pytest.mark.parametrize("name, source", [
    ("spi_mode0", """
        nop pins=1z00
        ready: pull when=tx
        transfer first=6 second=6 clock=P0 tx=P1 rx=P2 select=P3
        push when=after:6 pins=1--- hit=ready
    """),
    ("pulse_meter", """
        capture pin=P0 minimum=3
        wait captured
        read_capture
        push
        read_capture high_byte=1
        push
        halt
    """),
    ("pulse_tx", """
        nop pins=---0
        ready: pull when=tx
        pulses pin=P0 period=75 zero_high=21 one_high=42 hit=ready
    """),
    ("sni_rx", """
        .const BUFFER 512
        link mode=sni
        listen: receive_packet address=$BUFFER capacity=1518
        wait byte:0 miss=listen
        drain_packet address=$BUFFER
        halt
    """),
])
def test_golden_equivalence(name, source):
    assert assemble(source) == golden(name)


def test_parallel_actions_and_macro_arguments():
    program = assemble("""
        .const DATA P2
        .macro accumulate reg pin
            add $reg when=!pins:---1:---0 send=lsb:P1 sample=msb:$pin miss=done
            restore $reg hit=0
        .endm
        accumulate R3 $DATA  ; two rows
        done: halt
    """)
    assert program == bytes.fromhex("0102911010069d03 0001000000000b03 0202000000000800")


def test_packet_literals_and_layout():
    program = assemble("""
        crc width=8 taps=0x8c
        data: store_packet address=128 data=11223344
        send_packet address=128 length=4 pid=tx
        halt
    """)
    assert program == bytes.fromhex(
        "0101000000119f1e 0200000000001f2e 0300000000001f3e 0400000000001f4e "
        "0544332211101f7e 0600080004101f6e 0606000000000800"
    )


DIAGNOSTICS = [
    ("; blank", 1, "empty table"),
    ("halt\nagain: halt\nagain: halt", 3, "duplicate"),
    ("here: nop hit=missing\nhalt", 1, "undefined label"),
    ("nop\nwatch timeout=100 on_timeout=missing\nhalt", 2, "undefined label"),
    ("nop\nnop", 2, "outside program"),
    ("dispatch 1 hit=table\ntable: halt\nhalt", 1, "overlaps mask"),
    ("crc\nread_packet address=8\nhalt", 2, "overlaps instruction"),
    ("nop\n.align 3", 2, "power of two"),
    ("nop\nload 256", 2, "does not fit"),
    ("save R4", 1, "does not fit"),
    ("load", 1, "requires an operand"),
    ("load 1 hit=0 hit=1", 1, "duplicate operand"),
    ("nop wrong=0", 1, "unknown rule operand"),
    ("wait byte:0x100:0", 1, "does not fit"),
    ("wait unknown", 1, "invalid predicate"),
    ("transfer clock=P1 tx=P1", 1, "conflicting pin"),
    ("transfer tx=P1 miss=0", 1, "unexpected keyword"),
    ("image", 1, "unknown instruction"),
    ("load $MISSING", 1, "undefined constant"),
    (".const X 1\n.const X 2", 2, "duplicate constant"),
    (".macro m\nhalt", 1, "unterminated"),
    (".macro m\nm\n.endm", 2, "only instructions"),
    (".macro m x\nload $x\n.endm\nm", 4, "expects 1"),
    (".macro m\nnop hit=missing\n.endm\nm\nhalt", 4, "macro m, line 2"),
]


def test_golden_inventory():
    files = {p.stem for p in GOLDEN.glob("*.bin")}
    assert len(PROGRAMS) == len(files) == 23
    assert files == set(PROGRAMS)
    # The original 23 binaries stay immutable. Later profiles have independent
    # wire tests and CLI round trips instead of regenerated reference images.
    additional = {"raw_rx", "raw_tx", "can_tx", "jtag_idcode", "i2c_read", "i2c_target"}
    assert {p.stem for p in (ROOT / "examples/stdlib").glob("*.pe")} == files | additional
    for line in (GOLDEN / "SHA256SUMS").read_text().splitlines():
        checksum, filename = line.split()
        image = (GOLDEN / filename).read_bytes()
        assert 0 < len(image) <= 2048 and len(image) % 8 == 0, filename
        assert hashlib.sha256(image).hexdigest() == checksum, filename


@pytest.mark.parametrize("name", PROGRAMS)
def test_golden_programs(name, tmp_path):
    reference = golden(name)
    path = PEC.parent / "stdlib" / f"{name}.asm"
    assert path.with_suffix(".bin").read_bytes() == reference
    source = ROOT / "examples" / "stdlib" / f"{name}.pe"
    assert path.read_bytes() == subprocess.check_output([PEC, "compile", source])
    for argument in (path, name):
        out = tmp_path / f"{name}.bin"
        subprocess.run([PEC, "assemble", argument, "-o", out], check=True, cwd=tmp_path)
        assert out.read_bytes() == reference
        out.unlink()


def test_debug_output_is_exclusive(tmp_path):
    out = tmp_path / "existing.bin"
    out.write_bytes(b"unchanged")
    for command in (["assemble", SPI], ["compile", SPI.with_suffix(".pe")]):
        result = subprocess.run([PEC, *command, "--debug-info", "-o", out], capture_output=True)
        assert result.returncode == 2 and b"--debug-info" in result.stderr
        assert not result.stdout and out.read_bytes() == b"unchanged"


def test_listing_and_safety(tmp_path):
    src = tmp_path / "test.asm"
    src.write_bytes(SPI.read_bytes())
    listing = subprocess.check_output([PEC, src], text=True).splitlines()
    assert len(listing) == 14
    assert bytes.fromhex("".join(row.split()[1] for row in listing)) == golden("spi_responder")
    assert listing[8].split()[2:] == ["table"]
    alias = tmp_path / "alias"
    alias.symlink_to(src)
    for output in (src, alias):
        result = subprocess.run([PEC, src, "--output", output], capture_output=True)
        assert result.returncode == 2 and b"output must differ" in result.stderr
        assert src.read_bytes() == SPI.read_bytes()


@pytest.mark.parametrize("source, line, message", DIAGNOSTICS)
def test_diagnostics(source, line, message, tmp_path):
    src, out = tmp_path / "bad.asm", tmp_path / "old.bin"
    src.write_text(source)
    out.write_bytes(b"old")
    result = subprocess.run([PEC, src, "-o", out], capture_output=True, text=True)
    assert result.returncode == 2
    assert f"bad.asm:{line}" in result.stderr and message in result.stderr
    assert out.read_bytes() == b"old"


# Preserve the original encoder's checksums for hand-written boundary cases.
@pytest.mark.parametrize("text, digest", [
    ("""
        .const PIN P1
        .const VALUE 0b1000_0001
        .macro pair reg value
            load $value when=!pins:---1:---0 send=od:$PIN sample=lsb:P2
            save $reg when=space miss=0
        .endm
        pair R3 $VALUE
        restore 3 when=!equal
        xor R2 when=!count sample=none:P3
        cmp R1 when=!peer send=none:P2
        nop when=!after:65536
        watch timeout=65535 on_timeout=0 abort=--1-:--0- on_abort=done
        done: halt
    """, "a0eeed78a31a536dc64030269f1d236d37c85f8793f43cff71b3e8c9795ccca4"),
    ("""
        transfer first=4096 second=4096 bits=1 clock=P0 tx=P1 rx=P1 select=P2 sample_delay=15
        transfer source=edge mode=3 tx=P2 clock=P3 release=1
        transfer source=stretch first=2 mode=1 clock=P3 tx=P2 open_drain=1 release=1
        capture pin=P3 high=0 minimum=65535
        read_capture high_byte=1
        wait_level pin=P2 level=0 clocks=4096
        pulses pin=P3 period=4096 zero_high=4095 one_high=256 bits=1 lsb=1
        halt
    """, "b4644ee47dc3f8c16247719ecc58c4971532c7d072ac6d88a3b8e2ff6bfe0c54"),
    ("""
        link mode=nrz period=255 msb=1 invert=1 sync=0
        link mode=nrzi period=4 stuff=7 sync=255
        link mode=manchester period=254
        link mode=external collision=1
        link mode=sni collision=1
        link mode=usb turnaround=80
        crc width=32 taps=0xedb88320 seed=0xffffffff xorout=0xffffffff residue=0xdebb20e3
        crc
        receive_packet address=512 capacity=1536
        send_packet address=512 length=0 pid=0xd2
        send_packet address=512 pid=tx
        store_packet address=2044 data=1234abcd
        store_packet address=2047
        fill_packet address=2047 length=1
        drain_packet address=2047 length=1
        packet_meta field=status
        packet_meta field=length_hi
        packet_meta field=base
        packet_meta field=base_hi
        packet_meta field=valid
        halt
    """, "35a19f874d2c14173f7cac10b858cb965c3cbef20c6dc97ce4f45685c5850ab7"),
    ("nop\n" * 255 + "halt", "3dba95672eaec219643c91ea2448182a873ed08308487a6f60141d774c5592e1"),
    ("nop hit=255\n.align 256", "6574b40fb9bccdc7ccad26ce7b0eab4f4406fd87128b35ca4103bdfeb11fa342"),
])
def test_additional_encodings(text, digest, tmp_path):
    source = tmp_path / "extra.asm"
    source.write_text(text)
    binary = tmp_path / "extra.bin"
    subprocess.run([PEC, source, "--output", binary], check=True)
    listing = subprocess.check_output([PEC, source], text=True)
    data = binary.read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest
    assert data == bytes.fromhex("".join(row.split()[1] for row in listing.splitlines()))


def test_full_table_parallel_fields():
    """Combine valid fields across every PC, including backward targets and row 255."""
    rng = random.Random(811)
    predicates = ["always", "tx", "space", "count", "peer", "equal", "captured",
                  "byte:0x7f:0x12", "pins:0-1-:-10-", "after:65536"]
    actions = ["nop", "pull", "push", "load 0xa5", "copy", "set_count 127",
               "dec", "mark 1", "save R0", "restore R1", "xor R2", "add R3", "cmp R0"]
    rows = []
    for pc in range(256):
        action = actions[pc % len(actions)]
        when = rng.choice(["", "!"]) + rng.choice(predicates)
        tx, rx = rng.randrange(4), rng.randrange(4)
        pins = rng.choices("-01z", k=4)
        pins[3-tx] = "-"
        send = rng.choice(["none", "msb", "lsb", "od"])
        sample = rng.choice(["clear", f"lsb:P{rx}", f"msb:P{rx}"])
        rows.append(f"{action} when={when} pins={''.join(pins)} send={send}:P{tx} "
                    f"sample={sample} hit={rng.randrange(256)} miss={rng.randrange(256)}")
    assert hashlib.sha256(assemble(rows)).hexdigest() == (
        "e53dcbd696051b864922bb4189e1013b21148e36cbdb8a621f317f2b2760a4f5"
    )


@pytest.mark.parametrize("text", [
    "nop\n" * 256 + "halt", "nop\n" * 256, "nop\n" * 253 + "crc",
    "dispatch 3 hit=0", "watch timeout=1", "watch abort=1---", "halt hit=0",
    "wait after:0", "nop pins=---0 send=msb:P0", "mark 2", "load 0x1_0000_0000_0000_0000",
    "transfer tx=P0 rx=P1 mode=1 sample_delay=1", "transfer source=edge clock=P1 first=2",
    "transfer source=stretch clock=P1 tx=P0 mode=1", "transfer tx=P0 lsb=2",
    "pulses pin=P0 period=500 zero_high=100 one_high=257",
    "crc width=33", "crc width=8 taps=1", "link mode=usb turnaround=79",
    "send_packet address=256 length=0 pid=1", "store_packet address=2046 data=00010203",
    "receive_packet address=512 capacity=0", "drain_packet address=2000 length=0",
    "read_packet address=2048", "fill_packet address=5 length=1",
])
def test_invalid_encodings(text, tmp_path):
    source = tmp_path / "bad.asm"
    text += "\nhalt\n"
    source.write_text(text)
    result = subprocess.run([PEC, source], capture_output=True)
    assert result.returncode == 2 and not result.stdout
