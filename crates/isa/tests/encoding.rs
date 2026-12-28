// SPDX-License-Identifier: Apache-2.0
use pe_isa::*;

#[test]
fn watch_has_three_independent_addresses() {
    let guard = Instruction::Watch {
        abort: pattern("1---", "----").unwrap(),
        on_abort: Some(0),
        timeout: 60_000,
        on_timeout: Some(13),
    };
    assert_eq!(guard.encode(2, 14, None).unwrap(), 0x0300_ea60_0808_0f0d);
    assert!(guard.encode(2, 13, None).is_err());
}

#[test]
fn dispatch_checks_whole_table() {
    let d = Instruction::Rule(Rule {
        op: Op::Dispatch,
        imm: 3,
        when: Predicate::Byte {
            mask: 0xfc,
            value: 0xa0,
        },
        ..Rule::default()
    });
    assert_eq!(d.encode(4, 14, Some(8)).unwrap(), 0x0804_5fca_0000_0703);
    assert!(d.encode(4, 14, Some(9)).is_err());
    assert!(d.encode(4, 11, Some(8)).is_err());
}

#[test]
fn external_clock_cannot_use_timer_features() {
    let t = Transfer {
        source: Source::Edge,
        clock: Some(0),
        rx: Some(1),
        finish_on_sample: true,
        ..Transfer::default()
    };
    let encode = |t| Instruction::Transfer(t).encode(3, 14, None);
    assert_eq!(encode(t).unwrap(), 0x0410_0000_00e0_9f12);
    assert!(encode(Transfer {
        select: Some(3),
        ..t
    })
    .is_err());
    assert!(encode(Transfer { first: 10, ..t }).is_err());
    assert!(encode(Transfer { clock: None, ..t }).is_err());
}

#[test]
fn packet_storage_is_little_endian_and_must_fit_above_code() {
    let store = |address| {
        Instruction::Packet(Packet::Store {
            address,
            data: Some([0x11, 0x22, 0x33, 0x44]),
        })
        .encode(0, 2, None)
    };
    assert_eq!((store(16).unwrap() >> 24) as u32, 0x44332211);
    assert!(store(15).is_err());
    assert!(store(2044).is_ok());
    assert!(store(2045).is_err());
}

#[test]
fn zero_length_and_reusing_rx_length_are_distinct() {
    let send = |length| {
        Instruction::Packet(Packet::Send {
            address: 64,
            length,
            pid: Pid::Literal(0xd2),
        })
        .encode(0, 2, None)
        .unwrap()
    };
    assert_eq!(send(None), send(Some(0)) | 1);
    assert_ne!(send(None), send(Some(0)));
}

#[test]
fn final_row_cannot_implicitly_wrap() {
    let row = Instruction::Rule(Rule::default());
    assert!(row.encode(255, 256, None).is_err());
    assert!(row.encode(255, 256, Some(0)).is_ok());
    assert!(row.encode(0, 257, Some(0)).is_err());
    assert!(Crc::default().encode(252, 256).is_err());
    assert!(Crc::default().encode(251, 256).is_ok());
}
