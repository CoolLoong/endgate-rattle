# endgate_shell

L4 Linux multicore runtime shell. Uses `#![never_panics]` and depends on all lower crates and `@rattle_ds`.

## Purpose

Runs `SO_REUSEPORT` epoll shards, dual-stack TCP/UDP networking, NetherNet HTTP/HTTPS signaling, GameSpy 4 Query responses, the EGCP v1 control plane and Python plugin host process, background compute, I/O, and DNS worker pools, and the resident Blackbox ring buffer.

## Modules

- `server.rt` / `pump.rt` / `inbox.rt` / `tokens.rt`: spawns worker shard threads sized by `ENDGATE_SHARDS` (or CPU core count by default), each owning a `Kernel`, `TransportArena`, and `SignalingServer`. Cross-shard delivery uses `ShardInbox` and `EventFd` wakeups. Shard event loops run non-blocking I/O and state steps; disk, DNS, and ECDSA/RSA/DTLS crypto run on dedicated worker pools.
- `transport.rt` / `signaling_server.rt` / `leg_handle.rt` / `addr.rt`: dual-stack socket binding (`IPV6_V6ONLY=0` with IPv4 fallback when IPv6 is unavailable), IPv4-mapped address normalization, multi-candidate ICE collection, `/v1/join` HTTP/HTTPS signaling (terminating TLS 1.3 via the compute pool when `tls-certificate` and `tls-certificate-key` are configured), `show-ping-requests` logging obeying `enable-player-address-logging`, and linear `LegHandle` backend connections.
- `cluster.rt` / `control_plane.rt` / `blackbox.rt`: cross-shard player and server snapshots (including per-connection `1023` plugin message readiness), built-in permission nodes (`endgate.command.*`) merged with plugin grants, GS4 query aggregation, the local `0600` Unix socket (`endgate-control.sock`) plugin control plane, and player-channel plugin message dispatch. `Blackbox` keeps a resident ring buffer of startup, lifecycle, timeout, and error events dumped via `endgate dump`, `SIGUSR1`, or automatic error triggers.
- `compute_pool.rt` / `io_thread.rt` / `resolver.rt` / `drivers/`: cryptographic worker pool (`ENDGATE_COMPUTE_WORKERS`), async log and packet-capture I/O thread, DNS resolver thread, and JWKS, Ping, and bStats background drivers.
- `appender.rt` / `console.rt` / `keyfile.rt` / `os/`: rolling log files and console output, P-384 identity key, `forwarding-key-file` SPKI PEM, TLS PEM certificate chain and private key loaders (EC P-256, EC P-384, and RSA in SEC1, PKCS#1, or PKCS#8), and Linux epoll, socket, timerfd, and signal wrappers.

## Verification

```shell
bazel test //crates/endgate_shell/tests/os:shell_os_tests_test \
           //test/cases/e2e:e2e_tests_test \
           //test/cases/replay:replay_tests_test
```
