// SPDX-License-Identifier: Apache-2.0
use pe_assembler::assemble;

#[test]
fn handwritten_responder_matches_reference_words() {
    let spi = assemble(include_str!("../../../examples/spi_responder.asm")).unwrap();
    assert_eq!(
        spi.words,
        [
            0x010000000ff03000,
            0x0201109000000000,
            0x0300ea6008080f0d,
            0x0410000000e09f12,
            0x08055fca00000703,
            0x0c050000000003ff,
            0x0606000000000800,
            0x0707000000000800,
            0x0c0800000000033c,
            0x0c090000000003a5,
            0x0c0a0000000003c3,
            0x0c0b00000000035a,
            0x0d00000000e47f22,
            0x000d108080000000,
        ]
    );
    assert_eq!(spi.locations[6], spi.locations[7]);
    assert_eq!(spi.image()[..8], [1, 0, 0, 0, 0x0f, 0xf0, 0x30, 0]);
}

#[test]
fn macros_expand_before_address_resolution() {
    let source = ".const pin P3
        .const value 0x12
        .macro reply value
            load $value
            transfer tx=$pin
        .endm
        start: reply 0b11
        reply $value
        crc
        done: nop hit=start";
    let program = assemble(source).unwrap();
    assert_eq!(program.labels, [("start".into(), 0), ("done".into(), 8)]);
    assert_eq!(program.words[0] & 255, 3);
    assert_eq!(program.words[2] & 255, 0x12);
    assert_eq!(program.locations[0].expansion, Some(("reply".into(), 4)));
    assert_eq!(program.locations[1].line, 7);
    assert!(program.locations[4..8].iter().all(|loc| loc.line == 9));
}

#[test]
fn macro_diagnostic_has_both_source_lines() {
    let err = assemble(".macro jump label\n nop hit=$label\n.endm\njump absent").unwrap_err();
    assert_eq!(
        err.to_string(),
        "4 (macro jump, line 2): undefined label 'absent'"
    );
}

#[test]
fn invalid_and_out_of_range_inputs_are_errors() {
    for source in [
        "load 1__2",
        "load 0x",
        "load +",
        "load 010",
        "mark 0b10",
        "nop pins=💡",
        "load 0x1_0000_0000_0000_0000",
        "wait pins:---",
        ".align 512",
        "crc hit=0",
        "transfer tx=P1 mode=1 tx=P2",
        "restore R4",
        "halt sample=clear",
    ] {
        assert!(assemble(&format!("{source}\nhalt")).is_err(), "{source}");
    }
}
