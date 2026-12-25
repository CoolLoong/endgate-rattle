---
paths:
  - "resources/endgate.toml"
  - "crates/endgate_kernel/src/config/**"
  - "crates/endgate_formats/tests/formats/src/endgate.toml"
---

# Config layout

- Key order (upstream first, extensions appended): top-level keys, TOML tables, and keys inside upstream tables follow upstream Velocity (`default-velocity.toml`) order. Append repository-specific keys and tables at the end of their level instead of inserting them between upstream entries.
- Three-way template sync: keep `resources/endgate.toml`, `DEFAULT_CONFIG` in `crates/endgate_kernel/src/config/config.rt`, and `crates/endgate_formats/tests/formats/src/endgate.toml` byte-identical.
