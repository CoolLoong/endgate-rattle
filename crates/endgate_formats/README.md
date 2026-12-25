# endgate_formats

L0 data formats, compression, and text formatting library. Uses `#![total]` and reuses `@rattle//examples/zlib` for raw deflate.

## Purpose

Implements Bedrock batch compression and framing, Gzip encoding and decoding, CRC32/CRC32C checksums, JSON and TOML parsing, UTC time conversion, decimal formatting, and terminal log rendering.

## Modules

- `deflate_raw.rt` / `snappy.rt` / `gzip.rt`: raw deflate (decompression cap `MAX_DECOMPRESSED`), Snappy frames, and Gzip codecs with proved roundtrip theorems.
- `batch.rt`: splits and packs Bedrock batches by 1-byte algorithm header (`DEFLATE_HEADER`, `SNAPPY_HEADER`, `STORED_HEADER`) and varint frame length up to `MAX_FRAMES`; `can_pass_through` checks whether a compressed batch can pass through directly.
- `crc32.rt`: IEEE CRC32 and Castagnoli CRC32C checksums, including `mask_crc32c` and `unmask_crc32c`.
- `json.rt` / `toml.rt`: recursion-bounded (`MAX_JSON_DEPTH`, `MAX_TOML_DEPTH`) value parsers and JSON serialization.
- `fmt.rt` / `time.rt`: `push_u64_dec`, `push_i64_dec`, `push_u16_hex`, and `format_ip_port` shared across crates; `time.rt` converts Unix seconds to `UtcDateTime`, checks leap years, and parses RFC 2822 dates.
- `levels.rt` / `logfmt.rt`: log level parsing, console and file log line formatting, Minecraft `§` color code to ANSI escape translation, and `[server connection]` label formatting.
- `specs/` / `proofs/`: specifications and proofs for CRC32, compression roundtrips, batch framing, time conversion, JSON/TOML, and log formatting.

## Verification

Reuse `push_u64_dec` and `push_i64_dec` from this crate for decimal integer formatting in other crates.

```shell
bazel test //crates/endgate_formats/tests/compression:compression_tests_test \
           //crates/endgate_formats/tests/formats:formats_tests_test \
           //crates/endgate_formats/tests/logfmt:logfmt_tests_test
```
