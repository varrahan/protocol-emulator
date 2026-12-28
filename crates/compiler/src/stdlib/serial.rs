// SPDX-License-Identifier: Apache-2.0
use super::{Lane, Native, Options};
use std::fmt::Write;

pub(crate) fn level(pin: u8, value: char) -> String {
    let mut bits = ['-'; 4];
    bits[3 - pin as usize] = value;
    bits.iter().collect()
}

pub(crate) fn bit_clocks(hz: u64, baud: u64) -> Native<u64> {
    if baud == 0 {
        return Err("baud must be positive".into());
    }
    let (n, r) = (hz / baud, hz % baud);
    // Nearest integer, ties to even, without overflowing 2*r.
    let ticks = n + u64::from(r > baud - r || r == baud - r && n % 2 == 1);
    if !(4..=65536).contains(&ticks) {
        return Err("UART requires 4..65536 clocks per bit".into());
    }
    Ok(ticks)
}

pub(crate) fn uart_data(pin: u8, bit: u64) -> Vec<String> {
    let mid = bit / 2;
    let mut rows = if bit <= 8192 {
        vec![
            format!("wait after:{}", mid - 1),
            format!(
                "transfer first={} second={mid} tx=P{pin} lsb=1 mode=1",
                bit - mid
            ),
            format!("wait after:{} pins={}", bit - mid, level(pin, '1')),
        ]
    } else {
        let mut data = vec![format!("wait after:{bit} send=lsb:P{pin}"); 8];
        data.push(format!("wait after:{bit} pins={}", level(pin, '1')));
        data
    };
    rows.push(format!("wait after:{bit}"));
    rows
}

pub(super) fn uart(hz: u64, tx: bool, o: &mut Options) -> Native<Lane> {
    let pin = o.num("pin", 0) as u8;
    let bit = bit_clocks(hz, o.num("baud", 115200))?;
    let (low, high) = (level(pin, '0'), level(pin, '1'));
    let mut l = Lane::single(if tx { "TX" } else { "RX" }, pin);
    if tx {
        emit!(l, "nop pins={high}", "idle:", "pull when=tx pins={low}");
        let mut rows = uart_data(pin, bit);
        rows.last_mut().unwrap().push_str(" hit=idle");
        for row in rows {
            l.emit(&row);
        }
    } else {
        let mid = bit / 2;
        let confirm = mid - 1;
        emit!(
            l,
            "idle:",
            "wait pins:{low}:{high} sample=clear",
            "wait after:{confirm}",
            "wait pins:{low} miss=idle"
        );
        if bit <= 8192 {
            let second = bit - mid;
            l.emit(&format!("wait after:{}", second - 1));
            emit!(
                l,
                "transfer first={mid} second={second} rx=P{pin} lsb=1",
                "wait after:{confirm}"
            );
        } else {
            for _ in 0..8 {
                emit!(l, "wait after:{bit} sample=lsb:P{pin}");
            }
            l.emit(&format!("wait after:{}", bit - 1));
        }
        emit!(
            l,
            "push when=pins:{high} hit=idle miss=framing_error",
            "framing_error:",
            "halt"
        );
    }
    Ok(l)
}

pub(super) fn controller(query: bool, o: &mut Options) -> Native<Lane> {
    let mode = o.num("mode", 0);
    let half = o.num("half", if query { 10 } else { 6 });
    if mode > 3 || !(4..=65536).contains(&half) {
        return Err("expected SPI mode 0..3 and half period 4..65536 clocks".into());
    }
    let (idle, phase) = (mode / 2, mode % 2 == 1);
    let delay = if query {
        o.num("sample_delay", if phase { 0 } else { 2 })
    } else {
        0
    };
    if delay >= half || delay > 0 && phase {
        return Err("sample_delay requires CPHA=0 and must fit inside a half period".into());
    }
    let mut l = Lane::new(&["SCK", "MOSI", "MISO", "CS"]);
    emit!(l, "nop pins=1z0{idle}", "ready:", "pull when=tx");
    if half <= 4096 && delay < 16 {
        let shift = format!("transfer first={half} second={half} clock=P0 tx=P1 rx=P2 mode={mode}");
        emit!(l, "{shift} select=P3");
        if query {
            emit!(l, "{shift} sample_delay={delay}");
        }
    } else {
        let bits = if query { 16 } else { 8 };
        let send = if phase { "none" } else { "msb" };
        let edge = format!("wait after:{half} pins=---{}", 1 - idle);
        emit!(l, "nop pins=0--- send={send}:P1");
        for i in 0..bits {
            if phase {
                emit!(
                    l,
                    "{edge} send=msb:P1",
                    "wait after:{half} pins=---{idle} sample=msb:P2"
                );
            } else {
                let offset = if i >= 8 { delay } else { 0 };
                if offset != 0 {
                    emit!(l, "{edge}", "wait after:{offset} sample=msb:P2");
                } else {
                    emit!(l, "{edge} sample=msb:P2");
                }
                let send = if i == bits - 1 { "none" } else { "msb" };
                l.emit(&format!(
                    "wait after:{} pins=---{idle} send={send}:P1",
                    half - offset
                ));
            }
        }
    }
    emit!(l, "push when=after:{half} pins=1--- hit=ready");
    Ok(l)
}

pub(super) fn target(profile: &str, o: &mut Options) -> Native<String> {
    let timeout = o
        .numbers
        .remove("timeout")
        .map_or_else(|| "1ms".to_owned(), |t| format!("{t}cycles"));
    let (decl, action) = if profile == "spi.accumulator" {
        ("var sum=0;", "sum += command; spi.send(sum);".to_owned())
    } else {
        let base = o.num("base", 0xa0);
        let replies = o.num("replies", 0x3ca5c35a);
        if base > 252 || base % 4 != 0 || replies > u32::MAX as u64 {
            return Err("expected an aligned byte base and four packed reply bytes".into());
        }
        let mut arms = String::from("match command { ");
        for (i, v) in (replies as u32).to_be_bytes().iter().enumerate() {
            write!(arms, "{} => spi.send({v}); ", base + i as u64).unwrap();
        }
        write!(arms, "default => spi.send({}); }}", o.num("default", 255)).unwrap();
        ("", arms)
    };
    Ok(format!(
        "input SCK=P0; input MOSI=P1; output MISO=P2; input CS=P3;
        {decl} loop {{ wait CS==LOW && SCK==LOW; abort when CS==HIGH; timeout {timeout};
        let command=spi.receive(8); {action} wait CS==HIGH; }}"
    ))
}

pub(super) fn i2c(o: &mut Options) -> Native<Lane> {
    let rate = o.num("rate", 400000);
    let address = o.num("address", 0x50);
    if !matches!(rate, 100000 | 400000) || address > 127 {
        return Err("expected a 7-bit address and 100 or 400 kHz".into());
    }
    let (low, high) = if rate == 100000 { (300, 300) } else { (84, 66) };
    let mut l = Lane::new(&["SCL", "SDA"]);
    let start = address << 1;
    emit!(
        l,
        "idle:",
        "load {start} when=tx",
        "wait pins:--11 pins=--0z",
        "wait after:{high} pins=---0"
    );
    // Two synchronizer clocks on SCL high, four clocks for SDA release and ACK issue.
    let shift = format!(
        "transfer source=stretch clock=P0 mode=1 second={}",
        high - 2
    );
    let ack = low - 4;
    for phase in 0..2 {
        emit!(
            l,
            "{shift} first={low} tx=P1 open_drain=1",
            "wait after:3 pins=--z-",
            "{shift} first={ack} rx=P1 bits=1"
        );
        if phase == 0 {
            emit!(
                l,
                "pull when=byte:1:0 hit=data miss=nack",
                "nack:",
                "pull hit=stop",
                "data:"
            );
        }
    }
    let stop = low - 3;
    emit!(
        l,
        "stop:",
        "wait after:3 pins=--0-",
        "wait after:{stop} pins=---z",
        "wait pins:---1",
        "push when=after:{high} pins=--zz",
        "wait_level pin=P1 level=1 clocks={low} hit=idle"
    );
    Ok(l)
}

pub(crate) fn pulse_train(
    pin: u8,
    period: u64,
    zero: u64,
    one: u64,
    bits: u64,
    lsb: u64,
) -> String {
    format!(
        "pulses pin=P{pin} period={period} zero_high={zero} one_high={one} bits={bits} lsb={lsb}"
    )
}

pub(super) fn pulse(tx: bool, o: &mut Options) -> Lane {
    let pin = o.num("pin", 0) as u8;
    let mut l = Lane::single("DATA", pin);
    if tx {
        let train = pulse_train(
            pin,
            o.num("period", 75),
            o.num("zero_high", 21),
            o.num("one_high", 42),
            o.num("bits", 8),
            o.num("lsb", 0),
        );
        let low = level(pin, '0');
        emit!(
            l,
            "nop pins={low}",
            "ready:",
            "pull when=tx",
            "{train} hit=ready"
        );
    } else {
        let minimum = o.num("minimum", 3);
        let high = o.num("high", 1);
        emit!(
            l,
            "capture pin=P{pin} minimum={minimum} high={high}",
            "wait captured",
            "read_capture",
            "push",
            "read_capture high_byte=1",
            "push",
            "halt"
        );
    }
    l
}

pub(super) fn ps2(o: &mut Options) -> Lane {
    let mut l = Lane::new(&["CLK", "DATA"]);
    let timeout = o.num("timeout", 65535);
    emit!(
        l,
        "idle:",
        "watch",
        "set_count 8 when=pins:--00:---1 sample=clear",
        "watch timeout={timeout} on_timeout=idle hit=bit0"
    );
    for p in 0..2 {
        let other = 1 - p;
        emit!(
            l,
            "bit{p}:",
            "dec when=pins:---0:---1 sample=lsb:P1",
            "wait byte:0x80:0x80 hit=next{other} miss=next{p}",
            "next{p}:",
            "wait count hit=bit{p} miss=parity{p}",
            "parity{p}:",
            "wait pins:---0:---1",
            "wait pins:--{other}- hit=stop miss=discard"
        );
    }
    emit!(
        l,
        "discard:",
        "wait pins:---0:---1 hit=idle",
        "stop:",
        "wait pins:---0:---1",
        "push when=pins:--1- hit=idle miss=idle"
    );
    l
}
