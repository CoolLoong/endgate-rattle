# endgate_kernel

L3 per-shard sans-I/O proxy core. Uses `#![total]` and depends on the L0 to L3 library crates.

## Purpose

Coordinates all player sessions within one shard, TOML configuration parsing, validation, and hot reload, server routing and failover, rate limiting, built-in proxy commands, MOTD and backend ping aggregation, JWKS refresh scheduling, and plugin hook dispatch. External operations leave the kernel as an `Effect` list executed by `endgate_shell`.

## Modules

- `kernel.rt` / `handlers/`: `Kernel::step` and `Kernel::step_with_hooks` dispatch events across 10 handler modules (`client`, `leg`, `offer`, `compute`, `tick`, `config`, `console`, `keys`, `pings`, `plugin`). `Kernel` enforces the ghost invariant `players.taken == 0`; code holding a taken `PlayerEntry` calls static helpers and puts the entry back before calling `&self` methods.
- `arena.rt` / `registry.rt`: `GenerationalArena` is a linear generational handle pool without `Drop`, drained by `pop_any` and `destroy` on shutdown. `Registry` maintains uniqueness across player UUID, case-folded username, and `PlayerId`.
- `config/config.rt` / `config/server_info.rt`: parses `endgate.toml`, validates settings in `ProxyConfig::validate`, and preserves restart-only fields in `keep_restart_settings` during reload. Config dispatch mutates `&mut` targets using `match key` with `elim result` postconditions specified in `specs/Config.antt`.
- `routing.rt` / `motd.rt` / `ping.rt` / `jwks.rt`: forced-host and `try` server selection, disconnect failover, MOTD synthesis (`ping-passthrough = "disabled" | "description" | "all"`), backend ping refresh, and JWKS refresh timers.
- `command.rt` / `limits/` / `messages.rt` / `util.rt`: built-in commands (`/server`, `/glist`, `/send`, `/endgate`, `/shutdown`) execution and tab completion governed by plugin `PermissionsSetupEvent` grants (including per-subcommand `/endgate` permissions and `AvailableCommands` injection masks), sliding-window rate limiters (`IntervalledCounter`, `PacketLimits`, `RatelimiterCore`), and user messages.

## Verification

```shell
bazel test //crates/endgate_kernel/tests/config:kernel_config_tests_test \
           //crates/endgate_kernel/tests/limits:kernel_limits_tests_test \
           //crates/endgate_kernel/tests/replay:kernel_replay_tests_test
```
