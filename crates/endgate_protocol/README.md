# endgate_protocol

L2 Bedrock protocol adaptation and rewriting library. Uses `#![total]` and depends on `endgate_protocol_gen` and `endgate_wire`.

## Purpose

Normalizes multi-version generated packet code into version-independent domain models and implements frame classification, in-place entity ID rewriting, proxy command injection, and plugin message framing for `endgate_session` and `endgate_kernel`.

## Modules

- `raw.rt` / `classify.rt`: parses Bedrock frame headers (packet ID and sub-client IDs) and pre-version `RequestNetworkSettings`; `plan_frame` classifies each frame for pass-through, ID scanning, view decoding, or drop.
- `domain.rt` / `view_map.rt` / `encode.rt`: version-independent `Clientbound` and `Serverbound` enums; `view_map.rt` maps per-version `PacketView` values into domain views, and `encode.rt` encodes domain values for a target protocol version.
- `rewrite.rt`: `rewrite_frame` runs generated scanners to collect entity ID `Patch` edits and calls `endgate_wire::splice_into`; `first_join_start_game` extracts `StartGameView` on initial join.
- `commands_inject.rt`: decodes backend `AvailableCommands`, merges built-in proxy commands and plugin commands (`PluginCommandDecl`) filtered by `InjectSpec` and the player's permission bitmask (`builtin_mask`, including per-subcommand `/endgate` permissions), and re-encodes the packet for client tab completion.
- `plugin_msg.rt`: encodes and decodes custom player-channel plugin messages (`PLUGIN_MESSAGE_PACKET_ID = 1023`, `PLUGIN_REGISTER_CHANNEL = "endgate:register"`, wire payload `channel + raw bytes`) matching `python/endgate_bridge/`.

## Verification

When adding a packet type handled by the proxy, add its enum variant in `domain.rt` and update `view_map.rt` and `classify.rt`.

```shell
bazel test //crates/endgate_protocol/tests:protocol_tests_test
```
