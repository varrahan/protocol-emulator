// SPDX-License-Identifier: Apache-2.0
use pe_compiler::{compile_source, Buffer, Site, Span};

const SPI: &str = include_str!("../../../examples/spi_responder.pe");
const BUFFER: &str = include_str!("../../../examples/buffer_check.pe");

fn loop_source(declarations: &str, body: &str) -> String {
    format!(
        "protocol Demo {{ clock 60MHz; input SCK=P0; input MOSI=P1;
        output MISO=P2; input CS=P3; {declarations} loop {{ {body} }} }}"
    )
}

#[test]
fn dispatch_padding_and_reply_deadline() {
    let expected =
        pe_assembler::assemble(include_str!("../../../examples/spi_responder.asm")).unwrap();
    let src = SPI.replace("clock 60MHz;", "clock 60MHz; spi_clock 7500kHz;");
    let target = compile_source(&src, true).unwrap();
    assert_eq!(target.program.words, expected.words);
    assert_eq!(target.report.padding, 2);
    assert_eq!(
        target.report.reply,
        Some(Span {
            minimum: 3,
            maximum: Some(3)
        })
    );
    assert_eq!(target.source_lines.len(), 14);
    assert_eq!(target.source_lines[4], target.source_lines[6]);
    assert_eq!(target.source_lines[4], target.source_lines[7]);
    assert!(compile_source(&src.replace("7500kHz", "7501kHz"), true)
        .unwrap_err()
        .message
        .contains("edge gap of at least 4"));
}

#[test]
fn whole_channel_sources_have_one_origin_even_for_crc_rows() {
    for source in [
        include_str!("../../../examples/stdlib/spi_responder.pe"),
        include_str!("../../../examples/stdlib/raw_rx.pe"),
        include_str!("../../../examples/stdlib/usb_button.pe"),
    ] {
        let result = compile_source(source, true).unwrap();
        assert_eq!(result.source_lines, vec![3; result.program.words.len()]);
        assert_eq!(result.report.rows, result.program.words.len());
        assert_eq!(
            result.program.words,
            pe_assembler::assemble(&result.assembly).unwrap().words
        );
    }
}

#[test]
fn fusion_and_sram_preserve_loop_bounds() {
    let opt = compile_source(BUFFER, true).unwrap();
    let plain = compile_source(BUFFER, false).unwrap();
    assert_eq!(
        opt.report.loop_clocks,
        Some(Span {
            minimum: 39,
            maximum: Some(41)
        })
    );
    assert_eq!(opt.report.loop_clocks, plain.report.loop_clocks);
    assert_eq!(
        (opt.report.rows, plain.report.rows, opt.report.fused),
        (14, 16, 2)
    );
    assert_eq!(
        opt.report.buffers[0].1,
        Buffer {
            address: 2040,
            size: 8
        }
    );
    assert_eq!(opt.report.registers[1].1, 0);
    assert_eq!(plain.report.registers[1].1, 1);
    let tight = loop_source("buffer exact[2032];", "delay 2cycles; MISO=HIGH;");
    assert_eq!(compile_source(&tight, true).unwrap().report.free_bytes(), 0);
    assert!(compile_source(&tight, false)
        .unwrap_err()
        .message
        .contains("overlap"));
}

#[test]
fn guards_preserve_previous_iteration_registers() {
    let body = "let rx=spi.receive(8); spi.send(a); b=rx; spi.send(b); a=rx;";
    let regs = "var a=0; var b=0;";
    let normal = loop_source(regs, body);
    let guarded = loop_source(regs, &format!("abort when CS==HIGH; {body}"));
    assert_eq!(
        compile_source(&normal, true).unwrap().report.registers[1].1,
        0
    );
    assert_eq!(
        compile_source(&guarded, true).unwrap().report.registers[1].1,
        1
    );
}

#[test]
fn reused_register_and_live_value_limit() {
    let regs = "var a=0;var b=0;var c=0;var d=0;var e=0;";
    let mut body = "let rx=spi.receive(8);".to_owned();
    for name in ['a', 'b', 'c', 'd', 'e'] {
        body.push_str(&format!("{name}=rx; spi.send({name});"));
    }
    let src = loop_source(regs, &body);
    let compilation = compile_source(&src, true).unwrap();
    assert_eq!(compilation.report.registers.len(), 5);
    assert!(compilation.report.registers.iter().all(|(_, r)| *r == 0));
    assert!(compile_source(&src, false)
        .unwrap_err()
        .message
        .contains("four"));
    let live = loop_source(
        regs,
        "let rx=spi.receive(8); a+=rx;b+=rx;c+=rx;d+=rx;e+=rx;",
    );
    assert!(compile_source(&live, true)
        .unwrap_err()
        .message
        .contains("four"));
}

#[test]
fn counted_branches_and_budget() {
    let body = "repeat 3 {if CS==LOW {delay 2cycles;} else {delay 4cycles;}}";
    let src = loop_source("budget 24cycles;", body);
    let report = compile_source(&src, true).unwrap().report;
    assert_eq!(
        report.loop_clocks,
        Some(Span {
            minimum: 18,
            maximum: Some(24)
        })
    );
    assert!(compile_source(&src.replace("24cycles", "23cycles"), true).is_err());
}

#[test]
fn errors_point_back_to_the_source() {
    let src = "protocol Error { clock 60MHz; loop {\n  delay 1ns;\n}}";
    assert_eq!(
        compile_source(src, true).unwrap_err().site,
        Site { line: 2, column: 9 }
    );
    let full = format!(
        "protocol Full {{ clock 60MHz; loop {{\n{} }} }}",
        "delay 1us;\n".repeat(256)
    );
    assert_eq!(
        compile_source(&full, true).unwrap_err().site,
        Site {
            line: 257,
            column: 1
        }
    );
    let pin = loop_source("", "custom.pulses(MISO,1,4cycles,5cycles,1cycles);");
    let err = compile_source(&pin, true).unwrap_err();
    assert_eq!(err.site.line, 2);
    assert!(err.message.contains("pulse widths"));
}
