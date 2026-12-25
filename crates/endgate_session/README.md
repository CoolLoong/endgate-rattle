# endgate_session

L3 single-player linear session state machine library. Uses `#![total]` and depends on `endgate_auth`, `endgate_crypto`, `endgate_formats`, `endgate_protocol`, `endgate_protocol_gen`, and `endgate_wire`.

## Purpose

Drives one player's lifecycle: handshake and authentication, backend connection setup and modern forwarding, batch forwarding and rewriting, server switching with world cleanup and camera fade, and state suspension during plugin hooks.

## Modules

- `leg.rt` / `link.rt`: `LegRef<S>` is a linear backend handle without `Drop`. It transitions through `Pending`, `Transition`, and `Active`, and is consumed by `close_leg` or `ack_leg_down`; forgetting to close a leg causes a compile error. `Link` holds both the current and target legs during a switch and tracks transition and teardown via `Fade` and `OrphanStage`.
- `player.rt` / `login.rt` / `backend_login.rt`: `Player` models handshake, login, JWKS wait, plugin PreLogin/Login hooks, online play, and closing. `backend_login.rt` builds outbound backend login packets, signs `PLAYER_INFO_CLAIM` when `modern` forwarding is active, and verifies backend handshake responses.
- `client_in.rt` / `backend_in.rt` / `frames.rt`: handles bidirectional batches, passes compressed batches through when eligible, drops client-forged `packet_id = 1023` frames, intercepts backend `1023` plugin messages before client forwarding, caches injected commands in `CommandInjectCache`, and buffers client frames during switches in `pending_bytes` (up to `MAX_PENDING_BYTES`).
- `world.rt` / `playerlist.rt` / `joined.rt`: tracks entities, chunks, mob effects, scoreboards, boss bars, and player lists sent to the client, and generates cleanup packets before server switches.
- `compute.rt` / `types.rt`: defines `ComputeJob` and `ComputeResult` for offloaded cryptography, plus `Event`, `Effect`, and `LoggerName` exchanged with the shell.

## Verification

Keep `LegRef` and `Link` linear; adding `#[derive(Drop)]` breaks the linear resource invariant.

```shell
bazel test //crates/endgate_session/tests:session_tests_test
```
