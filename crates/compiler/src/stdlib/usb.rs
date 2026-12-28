// SPDX-License-Identifier: Apache-2.0
//! Low-speed device policy and descriptor layout for the revision 4 packet engine.
use super::{Lane, Native, Options};

const IN: u8 = 0x69;
const OUT: u8 = 0xe1;
const SETUP: u8 = 0x2d;
const ACK: u8 = 0xd2;
const NAK: u8 = 0x5a;
const STALL: u8 = 0x1e;
const DATA0: u8 = 0xc3;
const DATA1: u8 = 0x4b;

pub(super) fn nak(o: &mut Options) -> Native<Lane> {
    let addr = o.num("address", 0);
    let ep = o.num("endpoint", 0);
    if addr > 127 || ep > 15 {
        return Err("expected a 7-bit address and a 4-bit endpoint".into());
    }
    let buffer = o.buffer()?;
    let second = buffer + 1;
    let lo = addr | (ep & 1) << 7;
    let hi = ep >> 1;
    let mut l = Lane::new(&["DP", "DM", "OE"]);
    l.buffer("token", buffer, 10);
    emit!(
        l,
        "link mode=usb",
        "listen:",
        "receive_packet address={buffer} capacity=10",
        "wait byte:0 miss=listen",
        "packet_meta field=pid",
        "wait byte:{IN} miss=listen",
        "read_packet address={buffer}",
        "wait byte:{lo} miss=listen",
        "read_packet address={second}",
        "wait byte:7:{hi} miss=listen",
        "send_packet address={buffer} length=0 pid={NAK} hit=listen"
    );
    Ok(l)
}

const REPORT: &[u8] = &[
    5, 1, 9, 5, 0xa1, 1, 5, 9, 0x19, 1, 0x29, 1, 0x15, 0, 0x25, 1, 0x75, 1, 0x95, 1, 0x81, 2, 0x75,
    7, 0x95, 1, 0x81, 3, 0xc0,
];
const CONFIG: &[u8] = &[
    9,
    2,
    34,
    0,
    1,
    1,
    0,
    0x80,
    0x32,
    9,
    4,
    0,
    0,
    1,
    3,
    0,
    0,
    0,
    9,
    0x21,
    0x11,
    1,
    0,
    1,
    0x22,
    REPORT.len() as u8,
    0,
    7,
    5,
    0x81,
    3,
    1,
    0,
    10,
];

const DEV: usize = 1920;
const CFG: usize = 1940;
const DESC: usize = 1976;
const ZERO: usize = 2008;
const TOP: usize = 2010;
const STAGE: usize = 2012;
const ENABLED: usize = 2013;
const SAMPLE: usize = 2014;
const TOGGLE: usize = 2015;
const FRAME: usize = 2016;
const REQUEST: usize = 2032;
const CURRENT: usize = 2044;
const RESET: [u8; 4] = [0, 0, 0xff, DATA0];

fn branch(l: &mut Lane, value: u8, target: &str) {
    let n = l.lines;
    emit!(
        l,
        "wait byte:{value} hit={target} miss=next_{n}",
        "next_{n}:"
    );
}

fn receive(l: &mut Lane, at: usize) {
    emit!(
        l,
        "receive_packet address={at} capacity=10",
        "wait byte:0 miss=error",
        "packet_meta field=pid"
    );
}

fn button(l: &mut Lane, dest: &str) {
    emit!(
        l,
        "load 1 when=pins:1--- hit={dest} miss={dest}_low",
        "{dest}_low:",
        "load 0",
        "{dest}:"
    );
}

fn setup(l: &mut Lane) {
    // A valid SETUP supersedes the previous transfer. Keep this request
    // separate from incoming tokens until the status transaction commits it.
    let code = REQUEST + 1;
    let low = REQUEST + 2;
    let high = REQUEST + 3;
    let length = REQUEST + 6;
    receive(l, REQUEST);
    emit!(
        l,
        "wait byte:{DATA0} miss=listen",
        "packet_meta field=length",
        "wait byte:8 miss=listen",
        "send_packet address={FRAME} length=0 pid={ACK}",
        "read_packet address={code}"
    );
    for (v, name) in [
        (1, "getreport"),
        (6, "descriptor"),
        (5, "setaddr"),
        (9, "setconfig"),
        (0, "getstatus"),
        (8, "getconfig"),
        (10, "getinterface"),
    ] {
        branch(l, v, name);
    }
    emit!(
        l,
        "nop hit=unsupported",
        "getreport:",
        "read_packet address={REQUEST}",
        "wait byte:0xa1 miss=unsupported"
    );
    button(l, "current");
    emit!(
        l,
        "store_packet address={CURRENT}",
        "load 23 hit=save",
        "descriptor:",
        "read_packet address={REQUEST}",
        "wait byte:0x80:0x80 miss=unsupported",
        "read_packet address={high}"
    );
    branch(l, 1, "device");
    branch(l, 2, "configuration");
    branch(l, 0x21, "hid");
    emit!(
        l,
        "wait byte:0x22 hit=report miss=unsupported",
        "configuration:",
        "read_packet address={length}"
    );
    branch(l, 9, "config9");
    emit!(
        l,
        "load 7 hit=save",
        "getinterface:",
        "read_packet address={REQUEST}"
    );
    branch(l, 0x81, "interface");
    emit!(
        l,
        "wait byte:0x21 miss=unsupported",
        "read_packet address={high}",
        "wait byte:0 hit=status miss=unsupported"
    );
    for (name, mask, n) in [("setaddr", 0x80, 2), ("setconfig", 0xfe, 3)] {
        emit!(
            l,
            "{name}:",
            "read_packet address={REQUEST}",
            "wait byte:0 miss=unsupported",
            "read_packet address={high}",
            "wait byte:0 miss=unsupported",
            "read_packet address={low}",
            "wait byte:{mask}:0 miss=unsupported",
            "load {n} hit=save"
        );
    }
    for (name, n) in [
        ("unsupported", 0),
        ("status", 1),
        ("device", 4),
        ("report", 12),
        ("hid", 16),
        ("getstatus", 18),
        ("getconfig", 19),
        ("config9", 20),
        ("interface", 22),
    ] {
        emit!(l, "{name}:", "load {n} hit=save");
    }
    emit!(
        l,
        "save:",
        "store_packet address={STAGE} hit=listen",
        "control_out:"
    );
    receive(l, FRAME);
    emit!(
        l,
        "wait byte:{DATA1} miss=listen",
        "packet_meta field=length",
        "wait byte:0 miss=listen",
        "send_packet address={FRAME} length=0 pid={ACK} hit=unsupported"
    );
}

fn control_in(l: &mut Lane, device_len: usize) {
    emit!(l, "control_in:", "read_packet address={STAGE}");
    branch(l, 0, "stall");
    // Three status ZLPs, then descriptor fragments. Keep the successor in
    // TX until ACK so an IN retry repeats both the payload and the PID.
    let mut n = 1;
    for (addr, size) in [
        (ZERO, 0),
        (ZERO, 0),
        (ZERO, 0),
        (DEV, device_len),
        (CFG, CONFIG.len()),
        (DESC, REPORT.len()),
        (CFG + 18, 9),
        (ZERO, 2),
        (ENABLED, 1),
        (CFG, 9),
        (ZERO, 1),
        (CURRENT, 1),
    ] {
        for offset in (0..size.max(1)).step_by(8) {
            let pid = if offset & 8 != 0 { DATA0 } else { DATA1 };
            let next = n + 1;
            let successor = if offset + 8 < size { next } else { 0 };
            let pos = addr + offset;
            let length = 8.min(size - offset);
            emit!(
                l,
                "stage_{n}:",
                "wait byte:{n} miss=stage_{next}",
                "load {successor}",
                "send_packet address={pos} length={length} pid={pid} hit=ep0_ack"
            );
            n = next;
        }
    }
    emit!(
        l,
        "stage_{n}:",
        "stall:",
        "send_packet address={FRAME} length=0 pid={STALL} hit=listen",
        "ep0_ack:"
    );
    receive(l, FRAME);
    emit!(
        l,
        "wait byte:{ACK} miss=classify",
        "read_packet address={STAGE}"
    );
    branch(l, 2, "address_ack");
    let low = REQUEST + 2;
    emit!(
        l,
        "wait byte:3 hit=config_ack miss=save",
        "address_ack:",
        "read_packet address={low}",
        "save R0",
        "save R1",
        "read_packet address={TOP}",
        "xor R1 hit=save",
        "config_ack:"
    );
    l.literal(STAGE, &RESET);
    emit!(
        l,
        "read_packet address={low}",
        "copy",
        "store_packet address={ENABLED} hit=listen"
    );
}

pub(super) fn hid(o: &mut Options) -> Native<Lane> {
    let vid = o.num("vid", 0xffff);
    let product = o.num("product", 1);
    if vid.max(product) > 65535 {
        return Err("expected 16-bit USB identifiers".into());
    }
    let mut device = [18, 1, 0x10, 1, 0, 0, 0, 8, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1];
    device[8..10].copy_from_slice(&(vid as u16).to_le_bytes());
    device[10..12].copy_from_slice(&(product as u16).to_le_bytes());
    let mut l = Lane::new(&["DP", "DM", "OE", "BUTTON"]);
    l.report.registers = vec![("ep0".into(), 0), ("ep1".into(), 1)];
    l.buffer("descriptors", DEV, ZERO - DEV);
    l.buffer("state", ZERO, 8);
    l.buffer("frame", FRAME, 10);
    l.buffer("setup", REQUEST, 10);
    l.buffer("current", CURRENT, 1);
    l.emit("link mode=usb");
    l.literal(DEV, &device);
    l.literal(CFG, CONFIG);
    l.literal(DESC, REPORT);
    l.literal(ZERO, &[0, 0, 0x80, 0]);
    l.emit("reset:");
    l.literal(STAGE, &RESET);
    emit!(
        l,
        "read_packet address={ZERO}",
        "save R0",
        "read_packet address={TOP}",
        "save R1 hit=listen",
        "error:",
        "wait byte:6 hit=reset miss=listen",
        "listen:"
    );
    receive(&mut l, FRAME);
    l.emit("classify:");
    branch(&mut l, IN, "address");
    branch(&mut l, OUT, "address");
    let second = FRAME + 1;
    emit!(
        l,
        "wait byte:{SETUP} miss=listen",
        "address:",
        "read_packet address={second}",
        "wait byte:7:0 miss=listen",
        "read_packet address={FRAME}",
        "cmp R0",
        "wait equal hit=ep0 miss=other",
        "other:",
        "cmp R1",
        "wait equal hit=ep1 miss=listen",
        "ep0:",
        "packet_meta field=pid"
    );
    branch(&mut l, IN, "control_in");
    branch(&mut l, OUT, "control_out");
    setup(&mut l);
    control_in(&mut l, device.len());
    emit!(
        l,
        "ep1:",
        "packet_meta field=pid",
        "wait byte:{IN} miss=listen",
        "read_packet address={ENABLED}",
        "wait byte:1 miss=nak",
        "read_packet address={SAMPLE}",
        "wait byte:255 miss=report_in"
    );
    button(&mut l, "cache");
    emit!(
        l,
        "store_packet address={SAMPLE}",
        "report_in:",
        "read_packet address={TOGGLE}",
        "copy",
        "send_packet address={SAMPLE} length=1 pid=tx"
    );
    receive(&mut l, FRAME);
    emit!(
        l,
        "wait byte:{ACK} miss=classify",
        "load 255",
        "store_packet address={SAMPLE}",
        "read_packet address={TOGGLE}",
        "load {DATA1} when=byte:{DATA0} hit=flip miss=data0",
        "data0:",
        "load {DATA0}",
        "flip:",
        "store_packet address={TOGGLE} hit=listen",
        "nak:",
        "send_packet address={FRAME} length=0 pid={NAK} hit=listen"
    );
    Ok(l)
}
