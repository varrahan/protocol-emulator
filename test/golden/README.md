# Golden channel images

These 23 raw binaries came from the original Python program builders before
their removal. Each file matched the previous RTL verification record, the
Python compiler output and the Rust build byte for byte. The images contain
3,760 bytes total, with one big-endian 64-bit instruction per row.

Run `make check-golden` from the repository root to verify [SHA256SUMS](SHA256SUMS)
against these files and a fresh Rust build. `cargo test --workspace` compares
direct compilation and reassembled text to each image with optimization both
enabled and disabled. `make test` loads the fresh Rust outputs into the RTL.

The build writes only to the build directory. Keep the golden files and
manifest unchanged during normal builds and review any intentional changes
to the instruction bytes separately. The extra raw TX and RX examples have
their own assembly and wire tests outside this frozen set.
