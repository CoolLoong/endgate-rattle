---
name: add-protocol-version
description: Adds or updates a Bedrock protocol version in scripts/protocol_*.toml, regenerates crates/endgate_protocol_gen and layouts.lock, and validates golden vectors and replay tests. Use when adding or updating a Bedrock protocol version.
---

# Add protocol version

1. Update `scripts/protocol_versions.toml` and any changed layouts in `protocol_views.toml` or `protocol_encoders.toml`. Leave `crates/endgate_protocol_gen/` unedited by hand.
2. Run `python3 scripts/gen_protocol.py --bpc <bpc_dir> --dump-ir <ir_dir>` and confirm all 6 gates pass (`< 1,500` functions, `r.count`, pre-version field parity, game-rule isomorphism, zero handwritten Bedrock codecs in `crates/endgate_protocol/src/`, and expected `layouts.lock` diff).
3. Regenerate golden vectors (ID, CTRL, and all outbound ENC goldens): `python3 scripts/protocol_oracle.py make-golden --ir <ir_dir> --bpc-goldens <bpc_dir>/tests/goldens --out crates/endgate_protocol/tests/src/golden.rt`.
4. Update `crates/endgate_protocol/src/{domain,view_map,rewrite,encode}.rt` and `crates/endgate_kernel/src/limits/version.rt` as needed, and add the new version enum variant in `crates/endgate_protocol_gen/tests/src/main.rt` (`test_versions`) and `crates/endgate_kernel/tests/replay/src/scenarios_a.rt` (`r1_offline_login_all_versions`).
5. Run protocol and replay tests: `bazel test //crates/endgate_protocol_gen/tests:protocol_gen_tests_test //crates/endgate_protocol/tests:protocol_tests_test //crates/endgate_kernel/tests/replay:kernel_replay_tests_test //test/cases/replay:replay_tests_test --nocache_test_results`. `test/cases/replay` replays the pinned 2259 capture for regression checking; record a new capture when validating live traffic for a new version.
6. Update the protocol version range in `docs/architecture.md` and `CLAUDE.md`, then run the `verify` skill.
