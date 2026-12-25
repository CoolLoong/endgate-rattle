# Endgate (Rattle)

![Minecraft Bedrock](https://img.shields.io/badge/Minecraft%20Bedrock-1.26.40--1.26.71-62B47A?style=flat-square)
[![Language: Rattle](https://img.shields.io/badge/Language-Rattle-D97757?style=flat-square)](https://github.com/anthropics/rattle)
[![CI & Tests](https://img.shields.io/github/actions/workflow/status/CoolLoong/endgate-rattle/ci.yml?branch=main&style=flat-square&label=CI%20%26%20Tests)](https://github.com/CoolLoong/endgate-rattle/actions/workflows/ci.yml)
![Formal Verification](https://img.shields.io/badge/Verified-10%2F12%20crates%20%23!%5Btotal%5D%20%C2%B7%200%20axioms-099268?style=flat-square)
[![License: AGPL-3.0-only](https://img.shields.io/badge/License-AGPL--3.0--only-3B82F6?style=flat-square)](https://www.gnu.org/licenses/agpl-3.0.en.html)

> **Notice**: The [Rattle](https://github.com/anthropics/rattle) language, compiler, and standard library have not undergone an independent security audit. Even though this project is formally verified, overall security cannot be guaranteed, so running it directly in production is not recommended.

`endgate-rattle` is a [proved](docs/architecture.md) Minecraft: Bedrock Edition (NetherNet) proxy built with [Rattle](https://github.com/anthropics/rattle). It supports protocol versions 2168 to 2259 (Minecraft 1.26.40 to 1.26.71) and is built for [Endstone](https://github.com/EndstoneMC/endstone).

## Highlights

- High performance and low resource footprint: a single `3.1 MB` binary with zero runtime dependencies; at 1,000 concurrent players it uses `86.6 MiB` steady-state RAM and `1.26` CPU cores, with `193 µs` median RTT and `9.6 ms` median server switch latency (see [benchmarks](benchmark/README.md))
- Proved core: 10 of 12 crates are `#![total]` and the 2 runtime shell crates are `#![never_panics]`, compiled with `proved=True` and zero `.axioms` files (see [architecture](docs/architecture.md))
- Modeled after [Velocity](https://github.com/PaperMC/Velocity) with familiar configuration, commands, and user experience
- Server switching without reconnecting, online Xbox Live authentication, modern player info forwarding, forced hosts, and automatic failover
- Rate limiting, GameSpy 4 query, MOTD passthrough, HTTPS signaling (TLS 1.3), and resident blackbox dumps
- Built-in Python plugin system with a Velocity-style API

## Platform support

| OS | Architecture | Supported | Notes |
| :--- | :--- | :---: | :--- |
| Linux | `x86_64` (`x86-64-v3`) | ✅ | Only supported platform; requires AVX2 (roughly Intel 2013+ / AMD 2015+), older CPUs are not supported |
| Linux | `arm64` / other | ❌ | Not supported |
| Windows | All | ❌ | Not supported (Linux build can be tested under WSL2 `x86_64`) |
| macOS | All | ❌ | Not supported |

## Quick start

Download a prebuilt binary from [GitHub Releases](https://github.com/CoolLoong/endgate-rattle/releases) (or use a local build) and run it:

```shell
./endgate
```

## Developer guide

### Build toolchain

Building requires `linux/amd64` and the following tools:

- [Bazelisk](https://github.com/bazelbuild/bazelisk) (automatically installs Bazel `9.3.1` from `.bazelversion`)
- `binutils` (`objcopy`), `build-essential`, `python3`, `zstd`

### Build and verify

```shell
bazel build :endgate                                # Release build (-O3, x86-64-v3, proved=True)
bazel run :dev                                      # Development build (proved=False)
bazel test :all                                     # All 20 tests
find crates test -name '*.axioms'                   # Verify zero .axioms files
bazel run //test/cases/stress:stress                # Throughput and crypto stress tests
bazel run //test/cases/plugin_stress:plugin_stress  # Plugin host and Endstone bridge stress test
bazel run :benchmark                                # 10 to 1,000 player comparative benchmark
```

The release binary is output to `target/bazel-bin/crates/endgate_bin/endgate.o3`. See [docs/architecture.md](docs/architecture.md) and `crates/endgate_*/README.md` for architecture and module details.

## Acknowledgements

- Thanks to [EndstoneMC](https://github.com/EndstoneMC): their [Endgate](https://github.com/EndstoneMC/endgate) proxy and Bedrock protocol data toolchain provided substantial reference and help for this implementation.
- Thanks to [PaperMC / Velocity](https://github.com/PaperMC/Velocity): Velocity is a great proxy that inspired much of this project's architecture and API design.
- Thanks to [Anthropic / Rattle](https://github.com/anthropics/rattle): Rattle is a remarkably well-designed programming language.

## License

This project is licensed under the [GNU Affero General Public License v3.0 only](https://www.gnu.org/licenses/agpl-3.0.en.html) (`AGPL-3.0-only`).
