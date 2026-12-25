---
paths:
  - "crates/endgate_wire/**"
  - "crates/endgate_protocol_gen/**"
  - "crates/endgate_protocol/**"
  - "scripts/gen_protocol.py"
  - "scripts/protocol_gen/**"
  - "scripts/protocol_*.toml"
  - "scripts/protocol_oracle.py"
---

# Wire and protocol

- Code generation: leave `crates/endgate_protocol_gen/` unedited by hand. Update `scripts/protocol_*.toml` or `scripts/protocol_gen/`, regenerate the crate, and sync `layouts.lock` and `crates/endgate_protocol/tests/src/golden.rt`. Never hand-write Bedrock `Writer`/`Reader` codecs in `crates/endgate_protocol/src/{encode,view_map}.rt` or fast scanners in `rewrite.rt` (enforced by `gen_protocol.py --check`). Use the `add-protocol-version` skill when updating protocol versions.
- Packet path rules: pass-through packets skip full-struct decoding. Entity ID rewriting runs read-only scanning followed by `splice_into` (and passes through unchanged when the entity map is identity). Protocol version differences end at `endgate_protocol/src/domain.rt`.
