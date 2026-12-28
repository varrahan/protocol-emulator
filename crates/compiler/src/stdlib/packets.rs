// SPDX-License-Identifier: Apache-2.0
use super::{Lane, Native, Options};

fn listen(l: &mut Lane, addr: usize, capacity: u64) {
    emit!(
        l,
        "listen:",
        "receive_packet address={addr} capacity={capacity}",
        "wait byte:0 miss=listen"
    );
}

fn stream(l: &mut Lane, addr: usize, size: u64, tx: bool) {
    l.buffer("frame", addr, size as usize);
    if tx {
        emit!(
            l,
            "fill_packet address={addr} length={size}",
            "send_packet address={addr} length={size}"
        );
    } else {
        listen(l, addr, size);
        emit!(l, "drain_packet address={addr}");
    }
    l.emit("halt");
}

fn filter(l: &mut Lane, addr: usize, data: &[u8]) {
    for (i, b) in data.iter().enumerate() {
        let pos = addr + i;
        emit!(
            l,
            "read_packet address={pos}",
            "wait byte:0x{b:02x} miss=listen"
        );
    }
}

pub(super) fn ethernet(profile: &str, o: &mut Options) -> Native<Lane> {
    let phy = match profile {
        "ethernet.tx" | "ethernet.rx" => o.symbol("phy", "sni"),
        "ethernet.echo" => "manchester",
        _ => "sni",
    };
    let mut l = match phy {
        "sni" => Lane::new(&["CLK", "DATA", "VALID"]),
        "manchester" => Lane::new(&["DATA", "CARRIER"]),
        _ => return Err("phy must be sni or manchester".into()),
    };
    l.emit(if phy == "sni" {
        "link mode=sni"
    } else {
        "link mode=ethernet"
    });
    let addr = o.buffer()?;
    if profile == "ethernet.tx" {
        let length = o.num("length", 60);
        if !(1..=1514).contains(&length) {
            return Err("Ethernet body requires 1..1514 bytes".into());
        }
        stream(&mut l, addr, length, true);
    } else if profile == "ethernet.rx" {
        let capacity = o.num("capacity", 1518);
        if !(64..=1518).contains(&capacity) {
            return Err("Ethernet capacity including FCS must be 64..1518 bytes".into());
        }
        stream(&mut l, addr, capacity, false);
    } else {
        let kind = u16::try_from(o.num("ethertype", 0x88b5))
            .map_err(|_| "expected a 16-bit EtherType")?
            .to_be_bytes();
        if profile == "ethernet.echo" {
            l.report.registers.push(("octet".into(), 0));
            l.buffer("frame", addr, 1518);
            listen(&mut l, addr, 1518);
            filter(&mut l, addr + 12, &kind);
            for dst in addr..addr + 6 {
                let src = dst + 6;
                emit!(
                    l,
                    "read_packet address={dst}",
                    "save R0",
                    "read_packet address={src}",
                    "copy",
                    "store_packet address={dst}",
                    "restore R0",
                    "store_packet address={src}"
                );
            }
            emit!(l, "wait after:576", "send_packet address={addr} hit=listen");
        } else {
            let local = o.num("local", 0x020000000001);
            let remote = o.num("remote", 0x020000000002);
            if local.max(remote) >= 1 << 48 {
                return Err("expected 48-bit MAC addresses".into());
            }
            let tx = profile == "ethernet.reply";
            let (dst, src, payload) = if tx {
                (
                    remote,
                    local,
                    u32::try_from(o.num("response", 0x504f4e47))
                        .map_err(|_| "expected four response bytes")?,
                )
            } else {
                (
                    local,
                    remote,
                    u32::try_from(o.num("request", 0x50494e47))
                        .map_err(|_| "expected four request bytes")?,
                )
            };
            let data = [
                &dst.to_be_bytes()[2..],
                &src.to_be_bytes()[2..],
                &kind,
                &payload.to_be_bytes(),
            ]
            .concat();
            if tx {
                l.buffer("frame", addr, data.len().next_multiple_of(4));
                l.literal(addr, &data);
                let n = data.len();
                emit!(
                    l,
                    "ready:",
                    "mark 1 when=peer",
                    "send_packet address={addr} length={n}",
                    "mark 0 when=!peer hit=ready"
                );
            } else {
                l.buffer("frame", addr, 1518);
                listen(&mut l, addr, 1518);
                filter(&mut l, addr, &data);
                emit!(l, "mark 1", "mark 0 when=peer", "wait !peer hit=listen");
            }
        }
    }
    Ok(l)
}

pub(super) fn raw(tx: bool, o: &mut Options) -> Native<Lane> {
    let coding = o.symbol("coding", "nrz");
    let mut l = match coding {
        "nrz" | "nrzi" | "manchester" => Lane::new(&["DATA", "VALID"]),
        "external" => Lane::new(&["CLK", "DATA", "VALID"]),
        _ => return Err("coding must be nrz, nrzi, manchester or external".into()),
    };
    let length = o.numbers.remove("length");
    let capacity = o.numbers.remove("capacity");
    let width = o.num("width", 0);
    let size = match (tx, length, capacity) {
        (true, Some(n), None) if n > 0 => n,
        (false, None, Some(n)) if n > 0 => {
            if width % 8 != 0 || n < width / 8 {
                return Err("raw RX needs whole CRC bytes that fit in capacity".into());
            }
            n
        }
        (true, _, _) => return Err("custom.tx requires length and accepts no capacity".into()),
        _ => return Err("custom.rx requires capacity and accepts no length".into()),
    };
    let mut link = format!(
        "link mode={coding} period={} msb={} invert={} stuff={}",
        o.num("period", 6),
        o.num("msb", 0),
        o.num("invert", 0),
        o.num("stuff", 0)
    );
    if let Some(sync) = o.numbers.remove("sync") {
        link += &format!(" sync={sync}");
    }
    l.emit(&link);
    let taps = o.num("taps", 0);
    let seed = o.num("seed", 0);
    let xorout = o.num("xorout", 0);
    let residue = o.num("residue", 0);
    if width | taps | seed | xorout | residue != 0 {
        emit!(
            l,
            "crc width={width} taps={taps} seed={seed} xorout={xorout} residue={residue}"
        );
    }
    stream(&mut l, o.buffer()?, size, tx);
    Ok(l)
}
