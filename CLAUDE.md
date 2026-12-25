# CLAUDE.md

`endgate-rattle` is a Minecraft Bedrock (NetherNet) proxy written in Rattle. It supports protocol versions 2168 to 2259 (Minecraft 1.26.40 to 1.26.71), a Velocity 3.4 style Python plugin SDK, and player-channel plugin messaging (`packet_id = 1023`) for Endstone backends.

## Commands

```shell
bazel build :endgate                        # Release build: -O3, x86-64-v3, proved=True, whole_program=True
bazel run :dev                              # Development build: proved=False
bazel test :all                             # All 20 tests (add --nocache_test_results to force re-run)
bazel run :stress                           # Crypto microbenchmarks + 16-client and giant-packet stress tests
bazel run :plugin_stress                    # Plugin host + Endstone 1023 bridge stress test
bazel run :benchmark                        # 10 to 1,000 player comparative benchmark
python3 scripts/gen_protocol.py             # Regenerate crates/endgate_protocol_gen
find crates test -name '*.axioms'           # Verify zero .axioms files
```

## Gotchas

- Regenerate `crates/endgate_protocol_gen/` from `scripts/protocol_*.toml` via `scripts/gen_protocol.py`; leave generated files unedited.
- Keep zero `.axioms` files across the repository. Fix code or add lemmas when a proof fails, and keep specifications intact.
- Project targets inherit `no-cache` from `//bazel:defs.bzl`. Put the `@rattle` disk cache path in the untracked `user.bazelrc` file and keep `--disk_cache` out of `.bazelrc` and `target/`.
- Keep blocking I/O and ECDSA/RSA work out of the `endgate_shell` shard event loop. Offload them to `ComputePool` or dedicated threads and deliver results via `ShardInbox`.
- Run auto-formatters (`rattle_format`, `cargo fmt`, `ruff format`) and edit `benchmark/{results,assets,README.md,scripts/plot.py}` only when explicitly asked.
- Use the `verify` skill to validate changes.

## Code map

- `bazel/`: rule wrappers in `defs.bzl` and external repository rules.
- `crates/endgate_{wire,formats}/`: L0 `#![total]` scan-splice, CRC32C, compression, batching, JSON/TOML, and log formatting.
- `crates/endgate_{crypto,protocol_gen}/`: L1 `#![total]` SIMD AES-GCM, ECDSA, RSA, DRBG, and generated protocol code for 5 versions.
- `crates/endgate_{protocol,net,auth,control}/`: L2 `#![total]` packet rewriting, command injection, NetherNet/DTLS/SCTP/TLS 1.3/GS4 Query, authentication, and EGCP v1.
- `crates/endgate_{session,kernel}/`: L3 `#![total]` linear `Player` and `Link` state machines (with modern forwarding), `Kernel::step`, arena, registry, routing, and configuration.
- `crates/endgate_shell/`, `crates/endgate_bin/`: L4 `#![never_panics]` dual-stack multicore epoll shards, `ClusterState`, resident `Blackbox` ring buffer (`endgate dump`, `SIGUSR1`, and automatic error dumps), `ControlPlane`, `ComputePool`, CLI entrypoint, and single-file C terminal completion launcher.
- `python/`: standard-library `endgate_egcp`, `endgate_api`, `endgate_host`, and `endgate_bridge`.
- `scripts/`, `test/`, `benchmark/`, `docs/`, `Dockerfile`, `.github/workflows/`: protocol generator, shared `test/kit` and `test/cases`, benchmarks, architecture docs, and container/CI definitions.

## Terms

- Shard: an independent `SO_REUSEPORT` epoll thread owning a `Kernel` and `TransportArena`.
- Backend leg (`LegRef` / `LegHandle`): a linear connection handle (without `Drop`) from the proxy to one backend server.
- Scan-splice: generated packet scanners collect entity ID `Patch` edits and `splice_into` builds the rewritten frame in one pass.
- Suspended hook (`PluginHook`): a control-plane event carrying `hook_id` and `deadline_ms`, emitted when the matching bit in `hook_mask` is set.
- Control plane (EGCP v1): a 16-byte header protocol over a local `0600` Unix socket (`endgate-control.sock`) between the proxy and the Python plugin host. Proxy-to-Endstone plugin messages travel over the active player channel on `packet_id = 1023` (matching Velocity `PluginMessage`).
