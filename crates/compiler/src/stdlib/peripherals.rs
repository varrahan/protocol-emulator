// SPDX-License-Identifier: Apache-2.0
//! Protocols implemented entirely in firmware. All counts are channel clocks.
use super::{Lane, Native, Options};

fn address(o: &mut Options) -> Native<u64> {
    let a = o.num("address", 0x50);
    if a > 127 {
        return Err("expected a 7-bit address".into());
    }
    Ok(a * 2)
}

// One random read per START. Stage the bytes privately so that timeout
// cannot publish a partial sample. RX gets status followed by data on success.
pub(super) fn read(o: &mut Options) -> Native<Lane> {
    let write = address(o)?;
    let read = write + 1;
    let register = o.num("register", 1);
    let len = o.num("length", 1);
    let timeout = o.num("timeout", 60_000);
    let (lo, hi) = match o.num("rate", 400000) {
        100000 => (300, 300),
        400000 => (84, 66),
        _ => return Err("rate must be 100 or 400 kHz".into()),
    };
    if register > 255 || !(1..=4).contains(&len) || !(1..=65535).contains(&timeout) {
        return Err("expected byte register, length 1..4 and timeout 1..65535 clocks".into());
    }
    let mut l = Lane::new(&["SCL", "SDA"]);
    l.buffer("status", 2044, 4);
    let shift = format!("transfer source=stretch clock=P0 mode=1 second={}", hi - 2);
    let ack = lo - 4;
    emit!(
        l,
        "store_packet address=2044 data=00010200",
        "watch timeout={timeout} on_timeout=expired",
        "wait pins:--11",
        "wait_level pin=P1 level=1 clocks={lo}",
        "wait pins:--11 pins=--0z",
        "wait after:{hi} pins=---0"
    );
    for (i, byte) in [write, register, read].iter().enumerate() {
        if i == 2 {
            emit!(
                l,
                "wait after:{lo} pins=---z",
                "wait pins:--11",
                "wait after:{hi} pins=--0-",
                "wait after:{hi} pins=---0"
            );
        }
        emit!(
            l,
            "load {byte}",
            "{shift} first={lo} tx=P1 open_drain=1",
            "wait after:3 pins=--z-",
            "{shift} first={ack} rx=P1 bits=1",
            "nop when=byte:1:0 miss=nack"
        );
    }
    for i in 0..len {
        let level = if i + 1 == len { 'z' } else { '0' };
        emit!(
            l,
            "{shift} first={lo} rx=P1",
            "save R{i}",
            "wait after:2 pins=--{level}-",
            "{shift} first={ack} bits=1",
            "wait after:3 pins=--z-"
        );
        l.report.registers.push((format!("byte{i}"), i as u8));
    }
    // STORE/READ release pins, so postpone publication until after STOP.
    emit!(
        l,
        "set_count 0 hit=stop",
        "nack:",
        "set_count 1",
        "stop:",
        "wait after:3 pins=--0-",
        "wait after:{lo} pins=---z",
        "wait pins:---1",
        "wait after:{hi} pins=--zz",
        "wait_level pin=P1 level=1 clocks={lo}",
        "watch",
        "nop when=count hit=rejected miss=success",
        "success:",
        "read_packet address=2044",
        "push"
    );
    for i in 0..len {
        emit!(
            l,
            "restore R{i}",
            "store_packet address=2047",
            "read_packet address=2047",
            "push"
        );
    }
    emit!(
        l,
        "halt",
        "rejected:",
        "read_packet address=2045 hit=error",
        "expired:",
        "read_packet address=2046",
        "error:",
        "push",
        "halt"
    );
    Ok(l)
}

// Four writable bytes and a persistent register pointer. The watchdog
// recognizes repeated START even while waiting for the next data byte.
pub(super) fn target(o: &mut Options) -> Native<Lane> {
    let write = address(o)?;
    let read = write + 1;
    let init = o.num("initial", 0x0042_0000);
    if init > u32::MAX as u64 {
        return Err("initial must contain four bytes".into());
    }
    let mut l = Lane::new(&["SCL", "SDA"]);
    l.buffer("registers", 2040, 8);
    let receive = "transfer source=edge clock=P0 rx=P1";
    let guard = "watch abort=--01:--11 on_abort=start timeout=60000 on_timeout=idle";
    emit!(
        l,
        "store_packet address=2040 data={init:08x}",
        "store_packet address=2044 data=00000000",
        "idle:",
        "watch",
        "wait pins:--01:--11 pins=zzzz",
        "start:",
        "{guard}",
        "wait pins:---0",
        "{receive}",
        "nop when=byte:{read} hit=read miss=check",
        "check:",
        "nop when=byte:{write} miss=idle",
        "nop pins=--0-",
        "wait pins:---1",
        "wait pins:---0 pins=--z-",
        "{receive}",
        "nop when=byte:0xfc:0 miss=idle",
        "copy",
        "store_packet address=2044",
        "nop pins=--0-",
        "wait pins:---1",
        "wait pins:---0 pins=--z-",
        "next_write:",
        "{guard}",
        "{receive}",
        "copy",
        "read_packet address=2044"
    );
    for i in 0..4 {
        let a = 2040 + i;
        emit!(
            l,
            "nop when=byte:{i} miss=skip{i}",
            "store_packet address={a} hit=written",
            "skip{i}:"
        );
    }
    emit!(
        l,
        "nop hit=idle",
        "written:",
        "nop pins=--0-",
        "wait pins:---1",
        "wait pins:---0 pins=--z-",
        "read_packet address=2044"
    );
    for i in 0..4 {
        let next = (i + 1) % 4;
        emit!(
            l,
            "load {next} when=byte:{i} hit=save_index miss=inc{i}",
            "inc{i}:"
        );
    }
    emit!(
        l,
        "nop hit=idle",
        "save_index:",
        "store_packet address=2044 hit=next_write",
        "read:",
        "nop pins=--0-",
        "wait pins:---1",
        "wait pins:---0 pins=--z-",
        "next_read:",
        "{guard}",
        "read_packet address=2044"
    );
    for i in 0..4 {
        let a = 2040 + i;
        let next = (i + 1) % 4;
        emit!(
            l,
            "load {next} when=byte:{i} miss=read_skip{i}",
            "store_packet address=2044",
            "read_packet address={a} hit=send",
            "read_skip{i}:"
        );
    }
    emit!(
        l,
        "nop hit=idle",
        "send:",
        "copy",
        "transfer source=edge clock=P0 tx=P1 open_drain=1",
        "nop pins=--z-",
        "wait pins:---1 sample=msb:P1",
        "wait pins:---0",
        "nop when=byte:1:0 hit=next_read miss=idle"
    );
    Ok(l)
}

// The reset-selected data register must be IDCODE. Capture TDO on each
// rising edge and change TMS on falling edges, including the last bit.
pub(super) fn idcode(hz: u64, o: &mut Options) -> Native<Lane> {
    let rate = o.num("rate", 1_000_000);
    if rate == 0
        || hz % rate != 0
        || (hz / rate) % 2 != 0
        || !(4..=65536).contains(&(hz / rate / 2))
    {
        return Err("TCK needs an integral half period of 4..65536 clocks".into());
    }
    let half = hz / rate / 2;
    let mut l = Lane::new(&["TCK", "TMS", "TDI", "TDO"]);
    let sequence = [1, 1, 1, 1, 1, 0, 1, 0, 0]
        .into_iter()
        .chain([0; 31])
        .chain([1, 1, 0])
        .collect::<Vec<_>>();
    l.emit("nop pins=z010 sample=clear");
    for i in 0..sequence.len() {
        let shift = (9..41).contains(&i);
        let sample = if shift { " sample=lsb:P3" } else { "" };
        let op = if shift && (i - 9) % 8 == 7 {
            "push"
        } else {
            "nop"
        };
        let next = sequence.get(i + 1).copied().unwrap_or(0);
        emit!(
            l,
            "wait after:{half} pins=---1{sample}",
            "{op} when=after:{half} pins=--{next}0"
        );
    }
    emit!(l, "wait after:{half}", "halt");
    Ok(l)
}

fn bits(x: u64, n: u64) -> impl Iterator<Item = u8> {
    (0..n).rev().map(move |i| ((x >> i) & 1) as u8)
}

// Classical CAN base data frame. The image defines the frame. Only the
// compiler computes stuffing and CRC. Arbitration and ACK are live pin tests.
pub(super) fn can(hz: u64, o: &mut Options) -> Native<Lane> {
    let id = o.num("id", 0x123);
    let len = o.num("length", 0);
    let data = o.num("data", 0);
    let rate = o.num("rate", 500000);
    if id > 0x7ff || len > 8 || (len < 8 && data >> (len * 8) != 0) {
        return Err("expected an 11-bit ID and 0..8 bytes fitting length".into());
    }
    if rate == 0 || hz % rate != 0 || !(16..=372).contains(&(hz / rate)) {
        return Err("CAN needs 16..372 whole clocks per bit".into());
    }
    let period = hz / rate;
    let sample = period * 3 / 4;
    let mut raw = vec![0];
    raw.extend(bits(id, 11));
    raw.extend([0, 0, 0]); // RTR, IDE, r0
    raw.extend(bits(len, 4));
    raw.extend(bits(data, len * 8));
    let mut crc = 0u64;
    for &bit in &raw {
        let feedback = (crc >> 14) ^ u64::from(bit);
        crc = (crc << 1) & 0x7fff;
        if feedback != 0 {
            crc ^= 0x4599;
        }
    }
    raw.extend(bits(crc, 15));
    let mut frame = Vec::new();
    let (mut prev, mut run) = (1, 0);
    for (i, b) in raw.into_iter().enumerate() {
        frame.push((b, i <= 12 && b == 1));
        run = if prev == b { run + 1 } else { 1 };
        prev = b;
        if run == 5 {
            prev ^= 1;
            frame.push((prev, false));
            run = 1;
        }
    }
    let mut l = Lane::new(&["TXD", "RXD"]);
    l.buffer("status", 2044, 4);
    let idle = 11 * period;
    emit!(
        l,
        "store_packet address=2044 data=02000000",
        "nop pins=---1 sample=clear",
        "wait_level pin=P1 level=1 clocks={idle}",
        "nop pins=---0"
    );
    for (i, &(_, arbitrate)) in frame.iter().enumerate() {
        let next = frame.get(i + 1).map_or(1, |f| f.0);
        let mut delay = period;
        if arbitrate {
            // The input synchronizer contributes two clocks.
            let wait = sample + 1;
            emit!(l, "wait after:{wait}", "nop when=pins:--1- miss=lost");
            delay -= wait + 1;
        }
        emit!(l, "wait after:{delay} pins=---{next}");
    }
    let ack = period + sample + 2; // CRC delimiter, then sample the ACK slot
    let rest = 12 * period - sample - 2; // ACK remainder, delimiter, EOF and intermission
    emit!(
        l,
        "wait after:{ack} sample=msb:P1",
        "push when=after:{rest}",
        "halt",
        "lost:",
        "read_packet address=2044",
        "push",
        "halt"
    );
    Ok(l)
}
