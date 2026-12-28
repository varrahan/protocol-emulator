// SPDX-License-Identifier: Apache-2.0
//! Parse the operands of one statement. The ISA owns field layout, semantic
//! checks and the distinction between an absent operand and an explicit zero.
use crate::{name, Labels};
use pe_isa::{
    outputs, pattern, Crc, Instruction, Link, LinkMode, Meta, Op, Packet, Pid, Predicate, Rule,
    Sample, Send, Source, Transfer,
};

type Result<T> = std::result::Result<T, String>;

pub(super) fn number<T: TryFrom<u64>>(text: &str) -> Result<T> {
    let invalid = || format!("expected an integer, got '{text}'");
    let value = text.strip_prefix('+').unwrap_or(text);
    let (radix, digits) = match value.as_bytes() {
        [b'0', b'x' | b'X', ..] => (16, &value[2..]),
        [b'0', b'b' | b'B', ..] => (2, &value[2..]),
        [b'0', b'o' | b'O', ..] => (8, &value[2..]),
        _ => (10, value),
    };
    // Base-zero integer syntax. One underscore can follow a radix prefix.
    let mut prev_digit = radix != 10;
    let mut n = 0u64;
    for c in digits.bytes() {
        if c == b'_' && prev_digit {
            prev_digit = false;
            continue;
        }
        let digit = (c as char).to_digit(radix).ok_or_else(invalid)?;
        if radix == 10 && digits.starts_with('0') && digit != 0 {
            return Err(invalid());
        }
        n = n
            .checked_mul(radix.into())
            .and_then(|v| v.checked_add(digit.into()))
            .ok_or_else(invalid)?;
        prev_digit = true;
    }
    if digits.is_empty() || !prev_digit {
        return Err(invalid());
    }
    T::try_from(n).map_err(|_| format!("{n} does not fit {} bits", std::mem::size_of::<T>() * 8))
}

fn pin(s: &str) -> Result<u8> {
    number(s.strip_prefix('P').unwrap_or(s))
}

fn pins(s: &str) -> Result<u16> {
    let (now, prev) = s.split_once(':').unwrap_or((s, "----"));
    pattern(now, prev)
}

fn predicate(s: &str) -> Result<(bool, Predicate)> {
    use Predicate::*;
    let key = s.strip_prefix('!').unwrap_or(s);
    let pred = match key {
        "always" => Always,
        "tx" => Tx,
        "space" => Space,
        "count" => Count,
        "peer" => Peer,
        "equal" => Equal,
        "captured" => Captured,
        _ => match key.split_once(':') {
            Some(("pins", arg)) => Pins(pins(arg)?),
            Some(("after", arg)) => After(number(arg)?),
            Some(("byte", arg)) => {
                let (mask, value) = arg.split_once(':').unwrap_or(("255", arg));
                Byte {
                    mask: number(mask)?,
                    value: number(value)?,
                }
            }
            _ => return Err(format!("invalid predicate '{s}'")),
        },
    };
    Ok((s.starts_with('!'), pred))
}

fn ordinary(s: &str) -> Option<Op> {
    use Op::*;
    Some(match s {
        "nop" | "wait" => Nop,
        "pull" => Pull,
        "push" => Push,
        "load" => Load,
        "copy" => Copy,
        "set_count" => SetCount,
        "dec" => Dec,
        "dispatch" => Dispatch,
        "halt" => Halt,
        "mark" => Mark,
        "save" => Save,
        "restore" => Restore,
        "xor" => Xor,
        "add" => Add,
        "cmp" => Cmp,
        _ => return None,
    })
}

pub(super) fn instruction(s: &str) -> bool {
    ordinary(s).is_some()
        || matches!(
            s,
            "watch"
                | "transfer"
                | "capture"
                | "read_capture"
                | "wait_level"
                | "pulses"
                | "link"
                | "crc"
                | "receive_packet"
                | "send_packet"
                | "store_packet"
                | "read_packet"
                | "fill_packet"
                | "drain_packet"
                | "packet_meta"
        )
}

// At most 15 operands. Consume keys as we parse, then reject anything left.
#[derive(Default)]
struct Args<'a>(Vec<(&'a str, &'a str)>);

impl<'a> Args<'a> {
    fn add(&mut self, key: &'a str, value: &'a str) -> Result<()> {
        if !name(key) || value.is_empty() {
            return Err("expected name=value".into());
        }
        if self.0.iter().any(|(k, _)| *k == key) {
            return Err(format!("duplicate operand '{key}'"));
        }
        if self.0.len() >= 15 {
            return Err("too many operands".into());
        }
        self.0.push((key, value));
        Ok(())
    }

    fn take(&mut self, key: &str) -> Option<&'a str> {
        let i = self.0.iter().position(|(k, _)| *k == key)?;
        Some(self.0.swap_remove(i).1)
    }

    fn required(&mut self, key: &str) -> Result<&'a str> {
        self.take(key)
            .ok_or_else(|| format!("missing operand '{key}'"))
    }

    fn int<T: TryFrom<u64>>(&mut self, key: &str) -> Result<T> {
        number(self.required(key)?)
    }

    fn optional<T: TryFrom<u64>>(&mut self, key: &str) -> Result<Option<T>> {
        self.take(key).map(number).transpose()
    }

    fn flag(&mut self, key: &str, default: bool) -> Result<bool> {
        match self.optional::<u8>(key)? {
            Some(0) => Ok(false),
            Some(1) => Ok(true),
            None => Ok(default),
            _ => Err(format!("{key} must be 0 or 1")),
        }
    }

    fn target(&mut self, key: &str, labels: &Labels) -> Result<Option<usize>> {
        self.take(key)
            .map(|s| {
                if name(s) {
                    labels
                        .get(s)
                        .copied()
                        .ok_or_else(|| format!("undefined label '{s}'"))
                } else {
                    number(s)
                }
            })
            .transpose()
    }

    fn finish(&self, rule: bool) -> Result<()> {
        if let Some((key, _)) = self.0.first() {
            let kind = if rule {
                "unknown rule operand"
            } else {
                "unexpected keyword"
            };
            return Err(format!("{kind} '{key}'"));
        }
        Ok(())
    }

    fn rule(&mut self, op: Op, imm: u8, labels: &Labels) -> Result<Instruction> {
        let (invert, when) = predicate(self.take("when").unwrap_or("always"))?;
        let pins = outputs(self.take("pins").unwrap_or("----"))?;
        let send = match self.take("send") {
            None => (Send::None, 0),
            Some(s) => match s.split_once(':') {
                Some(("none", p)) => (Send::None, pin(p)?),
                Some(("msb", p)) => (Send::Msb, pin(p)?),
                Some(("lsb", p)) => (Send::Lsb, pin(p)?),
                Some(("od", p)) => (Send::OpenDrain, pin(p)?),
                _ => return Err("invalid send operand".into()),
            },
        };
        let sample = match self.take("sample") {
            None => (Sample::None, 0),
            Some("clear") => (Sample::Clear, 0),
            Some(s) => match s.split_once(':') {
                Some(("none", p)) => (Sample::None, pin(p)?),
                Some(("msb", p)) => (Sample::Msb, pin(p)?),
                Some(("lsb", p)) => (Sample::Lsb, pin(p)?),
                _ => return Err("invalid sample operand".into()),
            },
        };
        Ok(Instruction::Rule(Rule {
            op,
            imm,
            when,
            invert,
            pins,
            send,
            sample,
            miss: self.target("miss", labels)?,
        }))
    }

    fn transfer(&mut self) -> Result<Transfer> {
        let mut t = Transfer::default();
        t.source = match self.take("source").unwrap_or("timer") {
            "timer" => Source::Timer,
            "edge" => Source::Edge,
            "stretch" => Source::Stretch,
            other => return Err(format!("unknown transfer source '{other}'")),
        };
        t.first = self.optional("first")?.unwrap_or(t.first);
        t.second = self.optional("second")?.unwrap_or(t.second);
        t.bits = self.optional("bits")?.unwrap_or(t.bits);
        t.clock = self.take("clock").map(pin).transpose()?;
        t.tx = self.take("tx").map(pin).transpose()?;
        t.rx = self.take("rx").map(pin).transpose()?;
        t.select = self.take("select").map(pin).transpose()?;
        t.mode = self.optional("mode")?.unwrap_or(t.mode);
        t.sample_delay = self.optional("sample_delay")?.unwrap_or(t.sample_delay);
        t.lsb = self.flag("lsb", t.lsb)?;
        t.open_drain = self.flag("open_drain", t.open_drain)?;
        t.release = self.flag("release", t.release)?;
        t.finish_on_sample = self.flag("finish_on_sample", t.finish_on_sample)?;
        Ok(t)
    }

    fn link(&mut self) -> Result<Link> {
        let mode = match self.required("mode")? {
            "nrz" => LinkMode::Nrz,
            "nrzi" => LinkMode::Nrzi,
            "manchester" => LinkMode::Manchester,
            "external" => LinkMode::External,
            "usb" => LinkMode::Usb,
            "ethernet" => LinkMode::Ethernet,
            "sni" => LinkMode::Sni,
            other => return Err(format!("unknown link mode '{other}'")),
        };
        let mut link = Link::new(mode);
        link.period = self.optional("period")?;
        link.msb = self.flag("msb", link.msb)?;
        link.invert = self.flag("invert", link.invert)?;
        link.stuff = self.optional("stuff")?;
        link.sync = self.optional("sync")?;
        link.turnaround = self.optional("turnaround")?.unwrap_or(link.turnaround);
        link.collision = self.flag("collision", link.collision)?;
        Ok(link)
    }

    fn packet(&mut self, op: &str) -> Result<Packet> {
        Ok(match op {
            "receive_packet" => Packet::Receive {
                address: self.int("address")?,
                capacity: self.int("capacity")?,
            },
            "send_packet" => Packet::Send {
                address: self.int("address")?,
                length: self.optional("length")?,
                pid: match self.take("pid").unwrap_or("0") {
                    "tx" => Pid::Tx,
                    value => Pid::Literal(number(value)?),
                },
            },
            "store_packet" => Packet::Store {
                address: self.int("address")?,
                data: match self.take("data") {
                    None => None,
                    Some(s) if s.len() == 8 && s.bytes().all(|b| b.is_ascii_hexdigit()) => Some(
                        u32::from_str_radix(s, 16)
                            .map_err(|_| "invalid literal")?
                            .to_be_bytes(),
                    ),
                    _ => return Err("literal must be four bytes".into()),
                },
            },
            "read_packet" => Packet::Read {
                address: self.int("address")?,
            },
            "fill_packet" => Packet::Fill {
                address: self.int("address")?,
                length: self.int("length")?,
            },
            "drain_packet" => Packet::Drain {
                address: self.int("address")?,
                length: self.optional("length")?,
            },
            "packet_meta" => Packet::Meta(match self.required("field")? {
                "status" => Meta::Status,
                "length" => Meta::Length,
                "length_hi" => Meta::LengthHi,
                "pid" => Meta::Pid,
                "valid" => Meta::Valid,
                "base" => Meta::Base,
                "base_hi" => Meta::BaseHi,
                other => return Err(format!("unknown metadata field '{other}'")),
            }),
            _ => return Err(format!("unknown instruction '{op}'")),
        })
    }

    fn descriptor(&mut self, op: &str, labels: &Labels) -> Result<Instruction> {
        Ok(match op {
            "watch" => Instruction::Watch {
                abort: self.take("abort").map(pins).transpose()?.unwrap_or(0),
                on_abort: self.target("on_abort", labels)?,
                timeout: self.optional("timeout")?.unwrap_or(0),
                on_timeout: self.target("on_timeout", labels)?,
            },
            "transfer" => Instruction::Transfer(self.transfer()?),
            "capture" => Instruction::Capture {
                pin: pin(self.required("pin")?)?,
                high: self.flag("high", true)?,
                minimum: self.optional("minimum")?.unwrap_or(1),
            },
            "read_capture" => Instruction::ReadCapture {
                high_byte: self.flag("high_byte", false)?,
            },
            "wait_level" => {
                let level = self.int::<u8>("level")?;
                if level > 1 {
                    return Err("level must be 0 or 1".into());
                }
                Instruction::WaitLevel {
                    pin: pin(self.required("pin")?)?,
                    level: level == 1,
                    clocks: self.optional("clocks")?.unwrap_or(1),
                }
            }
            "pulses" => Instruction::Pulses {
                pin: pin(self.required("pin")?)?,
                period: self.int("period")?,
                zero_high: self.int("zero_high")?,
                one_high: self.int("one_high")?,
                bits: self.optional("bits")?.unwrap_or(8),
                lsb: self.flag("lsb", false)?,
            },
            "link" => Instruction::Link(self.link()?),
            _ => Instruction::Packet(self.packet(op)?),
        })
    }
}

fn operands<'a>(op: &str, args: &'a str) -> Result<(Args<'a>, u8)> {
    let mut tokens = args.split_whitespace();
    let mut options = Args::default();
    let mut imm = 0;
    let rule = ordinary(op);
    if let Some(action) = rule {
        if action.takes_operand() || op == "wait" {
            let value = tokens
                .next()
                .filter(|v| !v.contains('='))
                .ok_or_else(|| format!("{op} requires an operand"))?;
            if op == "wait" {
                options.add("when", value)?;
            } else if action.is_register() {
                imm = number(value.strip_prefix('R').unwrap_or(value))?;
            } else {
                imm = number(value)?;
            }
        }
    }
    for token in tokens {
        let (key, value) = token
            .split_once('=')
            .ok_or_else(|| format!("expected name=value, got '{token}'"))?;
        options.add(key, value)?;
    }
    Ok((options, imm))
}

/// Parse an individual instruction before layout. Labels, macros and
/// multi-row directives need the full assembler.
pub fn parse_instruction(text: &str) -> Result<(Instruction, Option<usize>)> {
    let (op, args) = crate::split(text.trim());
    single(op, args, &Labels::new())
}

fn single(op: &str, args: &str, labels: &Labels) -> Result<(Instruction, Option<usize>)> {
    let (mut options, imm) = operands(op, args)?;
    let hit = options.target("hit", labels)?;
    let rule = ordinary(op);
    let instruction = match rule {
        Some(action) => options.rule(action, imm, labels)?,
        None => options.descriptor(op, labels)?,
    };
    options.finish(rule.is_some())?;
    Ok((instruction, hit))
}

pub(super) fn encode(
    op: &str,
    args: &str,
    labels: &Labels,
    rows: usize,
    words: &mut Vec<u64>,
) -> Result<()> {
    let pc = words.len();
    if op == "crc" {
        let (mut options, _) = operands(op, args)?;
        let crc = Crc {
            width: options.optional("width")?.unwrap_or(0),
            taps: options.optional("taps")?.unwrap_or(0),
            seed: options.optional("seed")?.unwrap_or(0),
            xorout: options.optional("xorout")?.unwrap_or(0),
            residue: options.optional("residue")?.unwrap_or(0),
        };
        options.finish(false)?;
        words.extend(crc.encode(pc, rows)?);
    } else {
        let (instruction, hit) = single(op, args, labels)?;
        words.push(instruction.encode(pc, rows, hit)?);
    }
    Ok(())
}
