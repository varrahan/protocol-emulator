// SPDX-License-Identifier: Apache-2.0
use pe_compiler::{compile_source, Buffer, Site};

fn protocol(body: &str) -> String {
    format!("protocol Test {{ clock 60MHz; {body} }}")
}

#[test]
fn sequence_and_fallback_are_direct_edges() {
    let source = protocol(
        r#"
        subtree selected condition "pins:---1:---0";
        tree sequence {
            fallback {
                sequence { tick selected; condition "byte:0xf0:0xa0"; }
                condition "peer";
            }
            wait "tx";
            action "pull pins=--0- sample=msb:P2";
            tick selected;
        }
    "#,
    );
    let expected = pe_assembler::assemble(
        "
        nop when=pins:---1:---0 miss=2
        nop when=byte:0xf0:0xa0 hit=3 miss=2
        nop when=peer miss=7
        wait tx
        pull pins=--0- sample=msb:P2
        nop when=pins:---1:---0 miss=7
        halt
        halt
    ",
    )
    .unwrap();
    for opt in [false, true] {
        let c = compile_source(&source, opt).unwrap();
        assert_eq!(c.program.words, expected.words);
        assert_eq!(c.source_lines, [2, 5, 6, 8, 9, 2, 3, 3]);
        assert_eq!(c.report.rows, 8);
    }
}

#[test]
fn watchdog_routes_both_ordinary_exits_and_preempts_to_failure() {
    let source = protocol(
        r#"
        tree fallback {
            timeout 1us condition "peer";
            action "add R2";
        }
    "#,
    );
    let expected = pe_assembler::assemble(
        "
        watch timeout=60 on_timeout=4
        nop when=peer miss=3
        watch hit=5
        watch hit=4
        add R2
        halt
    ",
    )
    .unwrap();
    let c = compile_source(&source, true).unwrap();
    assert_eq!(c.program.words, expected.words);
    assert_eq!(c.report.registers, [("R2".into(), 2)]);
}

#[test]
fn tree_size_counts_expansions_terminals_and_scratch() {
    let source = include_str!("../../../examples/i2c_tree.pe");
    let c = compile_source(source, true).unwrap();
    assert_eq!(c.report.rows, 30);
    assert_eq!(c.report.free_bytes(), 1804);
    assert_eq!(
        c.report.buffers[0].1,
        Buffer {
            address: 2044,
            size: 4
        }
    );
    assert_eq!(
        c.program.words,
        pe_assembler::assemble(&c.assembly).unwrap().words
    );

    let full = |n| {
        protocol(&format!(
            "subtree step action \"nop\"; tree sequence {{ {} }}",
            "tick step;".repeat(n)
        ))
    };
    assert_eq!(
        compile_source(&full(255), true)
            .unwrap()
            .report
            .free_bytes(),
        0
    );
    assert!(compile_source(&full(256), true)
        .unwrap_err()
        .message
        .contains("256 rows"));
}

#[test]
fn retry_short_circuits_and_accounts_for_expansion() {
    let a = protocol(r#"tree retry 2 timeout 1us wait "peer";"#);
    let b = protocol(r#"tree fallback { timeout 1us wait "peer"; timeout 1us wait "peer"; }"#);
    let compiled = compile_source(&a, true).unwrap();
    assert_eq!(
        compiled.program.words,
        compile_source(&b, false).unwrap().program.words
    );
    assert_eq!(compiled.report.rows, 8);
    for (body, error) in [
        (r#"tree retry 0 wait "peer";"#, "1..255"),
        (r#"tree retry 256 wait "peer";"#, "0..255"),
        (r#"tree retry 255 retry 255 wait "peer";"#, "256 rows"),
    ] {
        assert!(compile_source(&protocol(body), true)
            .unwrap_err()
            .message
            .contains(error));
    }
}

#[test]
fn invalid_tree_nodes_are_diagnosed() {
    for (body, message) in [
        ("tree sequence {}", "empty sequence"),
        ("tree fallback {}", "empty fallback"),
        ("subtree a tick a; tree tick a;", "undefined subtree"),
        (
            "subtree a wait \"tx\"; subtree a wait \"space\"; tree tick a;",
            "duplicate subtree",
        ),
        ("tree condition \"after:2\";", "use wait"),
        ("tree condition \"pins:--11 pins=----\";", "one predicate"),
        ("tree action \"nop; halt\";", "quoted"),
        ("tree action \"halt\";", "control flow"),
        ("tree action \"dispatch 1\";", "control flow"),
        ("tree action \"watch\";", "control flow"),
        ("tree action \"push hit=0\";", "control flow"),
        ("tree action \"pull miss=0\";", "control flow"),
        ("tree action \"read_packet address=8\";", "overlaps"),
        ("tree timeout 0cycles wait \"tx\";", "1..65535"),
        (
            "subtree t timeout 1us wait \"tx\"; tree timeout 1ms tick t;",
            "nested timeouts",
        ),
        (
            "input IN=P0; tree condition \"tx\";",
            "directly follow clock",
        ),
    ] {
        let err = compile_source(&protocol(body), true).unwrap_err();
        assert!(err.message.contains(message), "{body}: {err}");
    }
    let source = protocol("subtree bad sequence {\n  action \"mark 2\";\n}\ntree tick bad;");
    assert_eq!(
        compile_source(&source, true).unwrap_err().site,
        Site { line: 2, column: 3 }
    );
}
