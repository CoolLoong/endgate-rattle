# endgate_control

L2 control-plane protocol (EGCP v1) library. Uses `#![total]` and depends on `endgate_crypto` and `endgate_wire`.

## Purpose

Defines the control-plane frame format, authentication handshake, event hook bitmasks, and management RPC codecs shared between the proxy and the local Python plugin host (`python/endgate_egcp/`).

## Modules

- `frame.rt`: 16-byte fixed header codec (`EGCP_VERSION = 1`, message type, flags, stream/request ID, payload length) with `MAX_FRAME_PAYLOAD = 4 MiB` and `MAX_PLUGIN_MESSAGE_PAYLOAD = 2 MiB`.
- `auth.rt`: handshake authentication (`MSG_SERVER_HELLO`, `MSG_CLIENT_AUTH`, `MSG_AUTH_OK`, `MSG_AUTH_ERR`) supporting local `0600` Unix socket peer authentication (`AUTH_METHOD_LOCAL_PEER`), managed-launch in-memory token HMAC-SHA256 (`AUTH_METHOD_HMAC_SHA256` with constant-time `ct_eq_32`), and P-384 ECDSA (`AUTH_METHOD_ECDSA_P384`).
- `lib.rt` / `msg.rt`: 25 event bitmask constants (`HOOK_PROXY_INIT` through `HOOK_PLAYER_TRANSFER`), registration and subscription messages (`0x0100..0x0106`), event dispatch and decisions (`0x0200..0x020A`), and management RPCs (`0x0300..0x033F`).

## Verification

When changing wire constants or message layouts, update the matching codecs in `python/endgate_egcp/`.

```shell
bazel build //crates/endgate_control
bazel run :plugin_stress
```
