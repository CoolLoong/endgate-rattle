# endgate_net

L2 sans-I/O network protocol state machine library. Uses `#![total]` and depends on `endgate_crypto` and `endgate_formats`.

## Purpose

Implements the Bedrock NetherNet stack (HTTP signaling, SDP, STUN, DTLS 1.2, SCTP, and packet reassembly), TLS 1.3 client and server state machines, HTTP/1.1 client, and GameSpy 4 Query. All network traffic flows through byte inputs and returned action values; socket I/O lives in `endgate_shell`.

## Modules

- `conn.rt` / `stun.rt` / `dtls.rt` / `sctp.rt` / `frame.rt`: `Host` and `Connection` drive multi-peer ICE/STUN checks, DTLS 1.2 handshakes and record protection, SCTP data channels (`PPID_BINARY`, `PPID_DCEP`), and reassembly (`Reassembler`, cap `MAX_PACKET`). Heavy DTLS handshake crypto returns `HostDatagramAction::OffloadDtls` for the compute pool.
- `sdp.rt` / `signal_http.rt` / `signaling_client.rt` / `identity.rt` / `cert.rt`: multi-candidate SDP encoding and parsing, `/v1/join` HTTP signaling requests and responses, `TLS_REFUSAL` alert frames, NetherNet identity signing and verification, and self-signed DTLS certificates with SHA-256 fingerprints.
- `tls13.rt` / `tls_client.rt` / `tls_server.rt` / `roots.rt` / `http1.rt` / `https_fetch.rt` / `ping_client.rt`: TLS 1.3 client and server state machines (`TLS_AES_128_GCM_SHA256`, `X25519` and `secp256r1`, `DOWNGRD` downgrade sentinel check, ALPN `http/1.1`, and `KeyUpdate` rotation), embedded root certificates, HTTP/1.1 response and chunked transfer decoding, `HttpsFetch` (for JWKS and bStats), and backend ping client.
- `gs4.rt`: GameSpy 4 UDP query handshake and status response codecs.
- `specs/` / `proofs/`: `Identity.antt`, `Tls13.antt`, and loop invariants covering signaling, TLS, and protocol transitions.

## Verification

```shell
bazel test //crates/endgate_net/tests/nethernet:net_nethernet_tests_test \
           //crates/endgate_net/tests/tls:net_tls_tests_test
```
