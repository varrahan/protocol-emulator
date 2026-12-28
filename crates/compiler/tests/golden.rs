// SPDX-License-Identifier: Apache-2.0
use pe_compiler::compile_source;
use std::fs;
use std::path::Path;

#[test]
fn library_matches_frozen_images() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let mut count = 0;
    for entry in fs::read_dir(root.join("test/golden")).unwrap() {
        let path = entry.unwrap().path();
        if !path.extension().is_some_and(|ext| ext == "bin") {
            continue;
        }
        let name = path.file_stem().unwrap().to_str().unwrap();
        let source = fs::read_to_string(root.join(format!("examples/stdlib/{name}.pe"))).unwrap();
        let expected = fs::read(&path).unwrap();
        for optimize in [false, true] {
            let result = compile_source(&source, optimize).unwrap();
            let assembled = pe_assembler::assemble(&result.assembly).unwrap();
            assert_eq!(
                result.program.image(),
                expected,
                "{name}, optimize={optimize}"
            );
            assert_eq!(assembled.image(), expected, "{name}, optimize={optimize}");
        }
        count += 1;
    }
    assert_eq!(count, 23);
}
