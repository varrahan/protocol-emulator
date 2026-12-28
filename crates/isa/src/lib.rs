// SPDX-License-Identifier: Apache-2.0
//! Revision 4 channel ISA. All program addresses are row indices. Packet
//! addresses are byte offsets in the same SRAM. Serialize words big-endian.
#![forbid(unsafe_code)]

mod packet;
mod transfer;
pub use packet::{Crc, Link, LinkMode, Meta, Packet, Pid};
pub use transfer::{Source, Transfer};

pub const ROWS: usize = 256;
pub const ROW_BYTES: usize = 8;
pub const SRAM_BYTES: usize = ROWS * ROW_BYTES;
const WATCH: u64 = 15 << 8;

type Result<T> = std::result::Result<T, String>;

fn field(value: impl Into<u64>, width: u32) -> Result<u64> {
    let value = value.into();
    if value >= 1 << width {
        return Err(format!("{value} does not fit {width} bits"));
    }
    Ok(value)
}

fn count(value: impl Into<u64>, width: u32) -> Result<u64> {
    field(
        value
            .into()
            .checked_sub(1)
            .ok_or("count must be positive")?,
        width,
    )
}

fn target(pc: usize, rows: usize) -> Result<u64> {
    if pc >= rows || rows > ROWS {
        return Err(format!("target {pc} outside program of {rows} rows"));
    }
    Ok(pc as u64)
}

fn extended(kind: u64, fields: u64) -> u64 {
    (1 << 12) | WATCH | (kind << 1) | fields
}

/// Input mask/value pair, written in P3..P0 order, current samples first.
pub fn pattern(now: &str, prev: &str) -> Result<u16> {
    if now.len() != 4 || prev.len() != 4 {
        return Err("expected four pins per pattern".into());
    }
    let mut value = 0;
    for pin in prev.bytes().chain(now.bytes()) {
        value = (value << 1)
            | match pin {
                b'-' => 0,
                b'0' => 0x100,
                b'1' => 0x101,
                _ => return Err("invalid input symbol".into()),
            };
    }
    Ok(value)
}

/// Two bits per pin. Zero holds the current drive.
pub fn outputs(pins: &str) -> Result<u8> {
    if pins.len() != 4 {
        return Err("expected four output symbols".into());
    }
    pins.bytes().try_fold(0, |state, pin| {
        Ok((state << 2)
            | match pin {
                b'-' => 0,
                b'0' => 1,
                b'1' => 2,
                b'z' => 3,
                _ => return Err("invalid output symbol".into()),
            })
    })
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(u8)]
pub enum Op {
    #[default]
    Nop = 0,
    Pull = 1,
    Push = 2,
    Load = 3,
    Copy = 4,
    SetCount = 5,
    Dec = 6,
    Dispatch = 7,
    Halt = 8,
    Mark = 9,
    Save = 10,
    Restore = 11,
    Xor = 12,
    Add = 13,
    Cmp = 14,
}

impl Op {
    pub fn is_register(self) -> bool {
        matches!(
            self,
            Self::Save | Self::Restore | Self::Xor | Self::Add | Self::Cmp
        )
    }

    pub fn takes_operand(self) -> bool {
        self.is_register()
            || matches!(
                self,
                Self::Load | Self::SetCount | Self::Dispatch | Self::Mark
            )
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(u8)]
pub enum Send {
    #[default]
    None = 0,
    Msb = 1,
    Lsb = 2,
    OpenDrain = 3,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(u8)]
pub enum Sample {
    #[default]
    None = 0,
    Msb = 1,
    Lsb = 2,
    Clear = 3,
}

#[derive(Clone, Copy, Debug, Default)]
pub enum Predicate {
    #[default]
    Always,
    Pins(u16),
    After(u32),
    Tx,
    Space,
    Byte {
        mask: u8,
        value: u8,
    },
    Count,
    Peer,
    Equal,
    Captured,
}

impl Predicate {
    fn encode(self) -> Result<u64> {
        let (key, arg) = match self {
            Self::Always => (0, 0),
            Self::Pins(pattern) => (1, pattern as u64),
            Self::After(clocks) => (2, count(clocks, 16)?),
            Self::Tx => (3, 0),
            Self::Space => (4, 0),
            Self::Byte { mask, value } => (5, u16::from_be_bytes([mask, value]) as u64),
            Self::Count => (6, 0),
            Self::Peer => (7, 0),
            Self::Equal => (7, 1),
            Self::Captured => (7, 2),
        };
        Ok((key << 44) | (arg << 28))
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Rule {
    pub op: Op,
    pub imm: u8,
    pub when: Predicate,
    pub invert: bool,
    pub pins: u8,
    pub send: (Send, u8),
    pub sample: (Sample, u8),
    pub miss: Option<usize>,
}

impl Rule {
    fn encode(self, pc: usize, rows: usize, hit: usize) -> Result<u64> {
        let tx = field(self.send.1, 2)?;
        let rx = field(self.sample.1, 2)?;
        if self.send.0 != Send::None && self.pins >> (2 * tx) & 3 != 0 {
            return Err("serial and static outputs drive the same pin".into());
        }
        if self.op.is_register() {
            field(self.imm, 2)?;
        } else if self.op == Op::Mark {
            field(self.imm, 1)?;
        } else if self.imm != 0 && !self.op.takes_operand() {
            return Err("operation has no immediate".into());
        }
        if self.op == Op::Dispatch {
            let mask = self.imm as usize;
            if hit & mask != 0 {
                return Err("dispatch base overlaps mask".into());
            }
            target(hit | mask, rows)?;
        }
        Ok((target(self.miss.unwrap_or(pc), rows)? << 48)
            | ((self.invert as u64) << 47)
            | self.when.encode()?
            | ((self.pins as u64) << 20)
            | (tx << 18)
            | ((self.send.0 as u64) << 16)
            | (rx << 14)
            | ((self.sample.0 as u64) << 12)
            | ((self.op as u64) << 8)
            | self.imm as u64)
    }
}

#[derive(Clone, Copy, Debug)]
pub enum Instruction {
    Rule(Rule),
    Watch {
        abort: u16,
        on_abort: Option<usize>,
        timeout: u16,
        on_timeout: Option<usize>,
    },
    Transfer(Transfer),
    Capture {
        pin: u8,
        high: bool,
        minimum: u16,
    },
    Pulses {
        pin: u8,
        period: u16,
        zero_high: u16,
        one_high: u16,
        bits: u8,
        lsb: bool,
    },
    ReadCapture {
        high_byte: bool,
    },
    WaitLevel {
        pin: u8,
        level: bool,
        clocks: u16,
    },
    Link(Link),
    Packet(Packet),
}

impl Instruction {
    /// Encode one resolved instruction. Absent hit means fall through, except
    /// for HALT which targets itself. Extended rows use the miss byte for data.
    pub fn encode(self, pc: usize, rows: usize, hit: Option<usize>) -> Result<u64> {
        target(pc, rows)?;
        let next = if let Self::Rule(Rule {
            op: Op::Halt,
            pins,
            send,
            sample,
            ..
        }) = self
        {
            if hit.is_some() || pins != 0 || send.0 != Send::None || sample.0 != Sample::None {
                return Err("halt releases all pins and has no hit target".into());
            }
            pc
        } else {
            hit.unwrap_or(pc + 1)
        };
        let payload = match self {
            Self::Rule(rule) => rule.encode(pc, rows, next)?,
            Self::Watch {
                abort,
                on_abort,
                timeout,
                on_timeout,
            } => {
                if abort != 0 && abort >> 8 == 0 {
                    return Err("abort pattern needs at least one significant bit".into());
                }
                if (abort != 0) != on_abort.is_some() {
                    return Err("supply abort pattern and on_abort together".into());
                }
                if (timeout != 0) != on_timeout.is_some() {
                    return Err("supply timeout in clocks and on_timeout together".into());
                }
                (target(on_abort.unwrap_or(0), rows)? << 48)
                    | ((timeout as u64) << 32)
                    | ((abort as u64) << 16)
                    | WATCH
                    | target(on_timeout.unwrap_or(0), rows)?
            }
            Self::Transfer(t) => t.encode()?,
            Self::Capture { pin, high, minimum } => {
                if minimum == 0 {
                    return Err("minimum width must be positive".into());
                }
                extended(
                    3,
                    ((minimum as u64) << 32) | (field(pin, 2)? << 19) | ((high as u64) << 14),
                )
            }
            Self::Pulses {
                pin,
                period,
                zero_high,
                one_high,
                bits,
                lsb,
            } => {
                if zero_high == 0 || one_high == 0 || zero_high.max(one_high) >= period {
                    return Err("pulse widths must fit inside the period".into());
                }
                extended(
                    4,
                    (count(one_high, 8)? << 48)
                        | (count(zero_high, 12)? << 36)
                        | (count(period, 12)? << 24)
                        | (count(bits, 3)? << 21)
                        | (field(pin, 2)? << 19)
                        | ((lsb as u64) << 7)
                        | (1 << 6),
                )
            }
            Self::ReadCapture { high_byte } => extended(5, high_byte as u64),
            Self::WaitLevel { pin, level, clocks } => extended(
                6,
                (count(clocks, 12)? << 36) | (field(pin, 2)? << 19) | ((level as u64) << 14),
            ),
            Self::Link(link) => link.encode()?,
            Self::Packet(packet) => packet.encode(rows)?,
        };
        Ok((target(next, rows)? << 56) | payload)
    }
}
