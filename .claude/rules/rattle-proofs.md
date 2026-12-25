---
paths:
  - "crates/**/*.rt"
  - "crates/**/*.antt"
  - "test/**/*.rt"
  - "test/**/*.antt"
---

# Rattle and proofs

- Assurance tiers (hard constraint):
  - Full `#![total]` with zero function-level `#[partial]` or `#[unconfined]` overrides: all 10 L0 to L3 pure compute and sans-I/O state machine crates (`endgate_{wire,formats,crypto,protocol_gen,protocol,net,auth,control,session,kernel}`). Every function terminates and has zero OS side effects.
  - `#![never_panics]` (with `#![total(derives)]` and scoped `#[partial]` or `#[unconfined]` where needed): L4 runtime crates (`endgate_shell`, `endgate_bin`) and test/stress binaries (`crates/*/tests/`, `test/`). Mark pure helper functions and test assertions `#[total]` inside L4 crates when possible.
- Proof and linearity rules: keep zero `.axioms` files across the repository, keep existing `ensures` postconditions intact, and leave linear handles and containers without `#[derive(Drop)]`.
- Idioms and hot path: use `match` or `matches!` for multi-way equality dispatch (`&str`, constants, tags, tuples) instead of long `if-else` chains. When mutating large structs with multiple heap fields, pass `&mut T` and return `Result<(), E>` (with `elim result` postconditions and early returns) so error paths avoid generating large `is_full` drop flags that overload SMT. Reuse proved lower-layer helpers for common codecs and decimal formatting (such as `endgate_formats::{push_u64_dec, push_i64_dec}`), and avoid duplicating proof lemmas or adding single-implementation abstraction layers. Target `x86-64-v3` with 128-bit `Simd<u8, 16>` (`Simd<u8, 32>::swizzle_dyn` lowers to lane-by-lane select chains).
- Formatting: run `rattle_format` only when explicitly permitted.
