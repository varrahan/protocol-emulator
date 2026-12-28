// SPDX-License-Identifier: Apache-2.0
use super::{count, extended, field, Result};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Source {
    Timer = 0,
    Edge = 1,
    Stretch = 2,
}

#[derive(Clone, Copy, Debug)]
pub struct Transfer {
    pub source: Source,
    pub first: u16,
    pub second: u16,
    pub bits: u8,
    pub clock: Option<u8>,
    pub tx: Option<u8>,
    pub rx: Option<u8>,
    pub select: Option<u8>,
    pub mode: u8,
    pub sample_delay: u8,
    pub lsb: bool,
    pub open_drain: bool,
    pub release: bool,
    pub finish_on_sample: bool,
}

impl Default for Transfer {
    fn default() -> Self {
        Self {
            source: Source::Timer,
            first: 1,
            second: 1,
            bits: 8,
            clock: None,
            tx: None,
            rx: None,
            select: None,
            mode: 0,
            sample_delay: 0,
            lsb: false,
            open_drain: false,
            release: false,
            finish_on_sample: false,
        }
    }
}

impl Transfer {
    pub(super) fn encode(self) -> Result<u64> {
        let timer = self.source == Source::Timer;
        let edge = self.source == Source::Edge;
        if self.clock.is_none() && self.tx.is_none() && self.rx.is_none() {
            return Err("transfer has no signal".into());
        }
        if !timer && self.clock.is_none() {
            return Err("external and stretching transfers need a clock pin".into());
        }
        if edge && (self.first != 1 || self.second != 1) {
            return Err("external clock determines phase duration".into());
        }
        if self.select.is_some() && !timer {
            return Err("automatic select requires timer mode".into());
        }
        // TX and RX may share a bidirectional pin, but never SCK or CS.
        if self.clock.is_some() && [self.tx, self.rx, self.select].contains(&self.clock)
            || self.select.is_some() && [self.tx, self.rx].contains(&self.select)
        {
            return Err("conflicting pin assignment".into());
        }
        if self.sample_delay > 0
            && (!timer
                || self.mode & 1 != 0
                || self.rx.is_none()
                || self.sample_delay as u16 >= self.second)
        {
            return Err("delay must fit the second phase of a timed CPHA=0 read".into());
        }
        if self.release && (timer || self.tx.is_none()) {
            return Err("release requires external or stretched TX".into());
        }
        if self.finish_on_sample && (!edge || self.mode & 1 != 0 || self.rx.is_none()) {
            return Err("early finish requires an external CPHA=0 sample".into());
        }
        if self.open_drain && self.tx.is_none() {
            return Err("open drain requires a transmit pin".into());
        }
        if self.source == Source::Stretch
            && (self.mode != 1 || self.tx.is_some() && (!self.open_drain || self.first < 2))
        {
            return Err("stretch needs mode 1, open-drain TX and two low clocks".into());
        }
        let fields = ((self.select.is_some() as u64) << 55)
            | (field(self.select.unwrap_or(0), 2)? << 53)
            | ((self.finish_on_sample as u64) << 52)
            | (field(self.sample_delay, 4)? << 48)
            | (count(self.first, 12)? << 36)
            | (count(self.second, 12)? << 24)
            | (count(self.bits, 3)? << 21)
            | (field(self.clock.unwrap_or(0), 2)? << 19)
            | (field(self.tx.unwrap_or(0), 2)? << 17)
            | (field(self.rx.unwrap_or(0), 2)? << 15)
            | (field(self.mode, 2)? << 13)
            | ((self.lsb as u64) << 7)
            | (((self.clock.is_some() && !edge) as u64) << 6)
            | ((self.tx.is_some() as u64) << 5)
            | ((self.rx.is_some() as u64) << 4)
            | ((self.release as u64) << 53)
            | self.open_drain as u64;
        Ok(extended(self.source as u64, fields))
    }
}
