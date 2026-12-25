# endgate_bin

L4 executable entrypoint and terminal launcher. Uses `#![never_panics]` and depends on `endgate_formats`, `endgate_kernel`, and `endgate_shell`.

## Purpose

Parses CLI flags, writes a default `endgate.toml` on first launch, validates configuration, logs startup status, and wraps the binary in a single-file C launcher with raw terminal mode, colored logs, Tab completion cycling, and persistent command history.

## Modules

- `src/main.rt`: parses `--config` (default `endgate.toml`) and `--key` (default `keys/server_identity_key.pem`). When the config file is missing, writes the default template with a random `metrics.id`, parses and validates it, and exits after printing all errors if validation fails. Starts the runtime with `ProxyServer::start_full`, registers `SIGINT`, `SIGTERM`, and `SIGUSR1` handlers, and starts the console thread.
- `launcher/main.c`: embedded with the compiled Rattle binary (`endgate_core` or `endgate_core.o3`) into one executable via `endgate_wrapped_binary` in `//bazel:defs.bzl`. Launches the Rattle payload via `memfd_create`, sets raw TTY mode (`termios`), renders colored log lines, cycles Tab/Shift+Tab completion candidates, and reads/writes `.console_history`.
- `BUILD.bazel`: defines the unproved development target `endgate` (root alias `:dev`) and the proved release target `endgate.o3` (root alias `:endgate`, `-O3`, `x86-64-v3`, `proved=True`, `whole_program=True`).

## Verification

```shell
bazel build :endgate
bazel run :dev
```
