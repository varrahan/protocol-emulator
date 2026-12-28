// SPDX-License-Identifier: Apache-2.0
use super::{extended, field, target, Result, ROW_BYTES, SRAM_BYTES};

fn packet(op: u64, fields: u64) -> u64 {
    extended(7, (op << 4) | fields)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LinkMode {
    Nrz,
    Nrzi,
    Manchester,
    External,
    Usb,
    Ethernet,
    Sni,
}

#[derive(Clone, Copy, Debug)]
pub struct Link {
    pub mode: LinkMode,
    pub period: Option<u8>,
    pub msb: bool,
    pub invert: bool,
    pub stuff: Option<u8>,
    pub sync: Option<u8>,
    pub turnaround: u8,
    pub collision: bool,
}

impl Link {
    pub fn new(mode: LinkMode) -> Self {
        Self {
            mode,
            period: None,
            msb: false,
            invert: false,
            stuff: None,
            sync: None,
            turnaround: 120,
            collision: false,
        }
    }

    pub(super) fn encode(self) -> Result<u64> {
        use LinkMode::*;
        let kind = match self.mode {
            Nrz => 0,
            Nrzi | Usb => 1,
            Manchester | Ethernet => 2,
            External | Sni => 3,
        };
        let framed = matches!(self.mode, Usb | Ethernet | Sni);
        let fixed = if self.mode == Usb { 40 } else { 6 };
        let period = self.period.unwrap_or(fixed);
        let stuff = self.stuff.unwrap_or(if self.mode == Usb { 6 } else { 0 });
        if period < 4 || kind == 2 && period % 2 != 0 || stuff != 0 && kind != 1 {
            return Err("invalid line period or stuffing mode".into());
        }
        if self.collision && kind != 3 {
            return Err("collision detection uses external clock mode".into());
        }
        if framed
            && (self.msb
                || self.invert
                || period != fixed
                || self.sync.is_some()
                || self.mode == Usb && (stuff != 6 || self.turnaround < 80))
        {
            return Err("invalid framed link parameters".into());
        }
        Ok(packet(
            0,
            (kind << 13)
                | ((framed as u64) << 15)
                | ((self.msb as u64) << 16)
                | ((self.invert as u64) << 17)
                | (field(stuff, 3)? << 18)
                | ((period as u64) << 21)
                | ((self.sync.is_some() as u64) << 29)
                | ((self.sync.unwrap_or(0) as u64) << 30)
                | ((self.turnaround as u64) << 38)
                | ((self.collision as u64) << 46),
        ))
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Crc {
    pub width: u8,
    pub taps: u32,
    pub seed: u32,
    pub xorout: u32,
    pub residue: u32,
}

impl Crc {
    pub const ROWS: usize = 4;

    /// The four setup rows always fall through, including the last one.
    pub fn encode(self, pc: usize, rows: usize) -> Result<[u64; Self::ROWS]> {
        target(pc, rows)?;
        target(pc + Self::ROWS, rows)?;
        if self.width > 32 {
            return Err("CRC width must be 0..32".into());
        }
        if self.width != 0 && self.taps >> (self.width - 1) == 0 {
            return Err("reflected polynomial must include its highest bit".into());
        }
        let mut words = [0; Self::ROWS];
        for (i, value) in [self.taps, self.seed, self.xorout, self.residue]
            .into_iter()
            .enumerate()
        {
            let data = field(value, self.width.into())? << 13;
            words[i] = (((pc + i + 1) as u64) << 56) | packet((i + 1) as u64, data);
        }
        words[0] |= (self.width as u64) << 45;
        Ok(words)
    }
}

#[derive(Clone, Copy, Debug)]
#[repr(u8)]
pub enum Meta {
    Status = 0,
    Length = 1,
    LengthHi = 2,
    Pid = 3,
    Valid = 4,
    Base = 5,
    BaseHi = 6,
}

#[derive(Clone, Copy, Debug)]
pub enum Pid {
    Literal(u8),
    Tx,
}

#[derive(Clone, Copy, Debug)]
pub enum Packet {
    Receive {
        address: u16,
        capacity: u16,
    },
    Send {
        address: u16,
        length: Option<u16>,
        pid: Pid,
    },
    Store {
        address: u16,
        data: Option<[u8; 4]>,
    },
    Read {
        address: u16,
    },
    Fill {
        address: u16,
        length: u16,
    },
    Drain {
        address: u16,
        length: Option<u16>,
    },
    Meta(Meta),
}

impl Packet {
    pub(super) fn encode(self, rows: usize) -> Result<u64> {
        // A missing length refers to a committed receive. Explicit zero is a
        // legal USB ZLP. The flag on STORE instead selects the TX shifter.
        let (op, address, size, fields) = match self {
            Self::Receive { address, capacity } => {
                if capacity == 0 {
                    return Err("empty receive buffer".into());
                }
                (5, address, capacity, (capacity as u64) << 24)
            }
            Self::Send {
                address,
                length,
                pid,
            } => {
                let pid_bits = match pid {
                    Pid::Tx => 1 << 43,
                    Pid::Literal(p) => {
                        if p != 0 && ((p >> 4) ^ (p & 15) != 15 || p & 3 == 0) {
                            return Err("invalid USB PID".into());
                        }
                        (p as u64) << 35
                    }
                };
                let n = length.unwrap_or(0);
                (
                    6,
                    address,
                    n,
                    ((n as u64) << 24) | pid_bits | length.is_none() as u64,
                )
            }
            Self::Store {
                address,
                data: Some(bytes),
            } => (7, address, 4, (u32::from_le_bytes(bytes) as u64) << 24),
            Self::Store {
                address,
                data: None,
            } => (7, address, 1, 1),
            Self::Read { address } => (8, address, 1, 0),
            Self::Fill { address, length } => {
                if length == 0 {
                    return Err("empty fill".into());
                }
                (9, address, length, (length as u64) << 24)
            }
            Self::Drain { address, length } => {
                if length == Some(0) {
                    return Err("empty drain".into());
                }
                let n = length.unwrap_or(0);
                (10, address, n, ((n as u64) << 24) | length.is_none() as u64)
            }
            Self::Meta(meta) => return Ok(packet(11, (meta as u64) << 13)),
        };
        field(size, 11)?;
        field(address, 11)?;
        if address as usize + size as usize > SRAM_BYTES {
            return Err("packet crosses end of SRAM".into());
        }
        if (address as usize) < rows * ROW_BYTES {
            return Err("packet overlaps instruction rows".into());
        }
        Ok(packet(op, fields | ((address as u64) << 13)))
    }
}
