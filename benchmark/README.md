# Bedrock 2259 NetherNet Proxy Benchmark

Loopback `linux/amd64` scaling benchmark for Bedrock `2259` (`1.26.70`) NetherNet proxies.

## Results Overview

**Bottom line:** Only `endgate-rattle` and `endgate-cpp` pass all six tiers up to `1,000` players (`beacon-proxy` (Go) and `WaterdogPE` (Java) fail at `500` players); `endgate-rattle` beats `endgate-cpp` on P99 RTT across all six tiers (`0.64-17.4` vs `0.71-18.9 ms`), and at `1,000` players leads P50/P95/P99 RTT (`193 µs` / `0.93 ms` / `17.4 ms` vs `216 µs` / `1.88 ms` / `18.9 ms`), uses `12.3x` less steady-state memory (`86.6` vs `1,068.5 MiB`), `42%` less CPU (`1.26` vs `2.19` cores), and achieves faster switch P50 (`9.6` vs `12.1 ms`).

Host: Linux `7.3.9-1-cachyos` (`x86_64`), Intel Core i7-14700HX (28 CPUs, 31 GiB RAM), `proxy=0-7`, `bench=8-27`, protocol `2259` (`1.26.70`).

![Bedrock 2259 NetherNet Proxy Scaling Benchmark](assets/benchmark_overview.png)

### Scaling Results (10 to 1,000 Concurrent Players)

A single proxy instance ramps continuously from `10` to `1,000` players; each tier runs the same realistic mixed workload for `3 x 4 s` measured rounds (`12 s` steady state). Cells show `RTT P50 / P99 | Switch P50 (P99) | CPU | Mean RSS (VmHWM) | FD Delta`.

| Players | Workload Rate | `endgate-rattle` | `endgate-cpp` | `beacon-proxy` (Go) | `WaterdogPE` (Java) |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **10** | `488 pkt/s`, `0.3 MiB/s`, `0.5 sw/s`, `0.5 lg/s` | **`328 µs`** / **`0.74 ms`** \| **`7.3 ms`** (`8.4 ms`) \| **`0.03 c`** \| **`13.4 MiB`** (`13.8 MiB`) \| `0` | `337 µs` / `0.78 ms` \| `9.7 ms` (`11.0 ms`) \| **`0.03 c`** \| `39.5 MiB` (`40.8 MiB`) \| `0` | `403 µs` / `0.92 ms` \| `10.7 ms` (`11.8 ms`) \| `0.12 c` \| `131.2 MiB` (`169.2 MiB`) \| `-7` | `406 µs` / `0.94 ms` \| `267.7 ms` (`316.9 ms`) \| `1.35 c` \| `3,107.0 MiB` (`3,121.3 MiB`) \| `-1` |
| **50** | `2.4k pkt/s`, `1.3 MiB/s`, `2.5 sw/s`, `2.5 lg/s` | `240 µs` / **`0.67 ms`** \| **`8.5 ms`** (`9.7 ms`) \| **`0.08 c`** \| **`18.7 MiB`** (`19.0 MiB`) \| `0` | **`233 µs`** / `0.71 ms` \| `10.1 ms` (`11.6 ms`) \| `0.09 c` \| `95.9 MiB` (`101.3 MiB`) \| `0` | `300 µs` / `0.84 ms` \| `11.3 ms` (`12.3 ms`) \| `0.43 c` \| `267.8 MiB` (`276.3 MiB`) \| `+3` | `333 µs` / `0.80 ms` \| `266.1 ms` (`316.0 ms`) \| `1.65 c` \| `3,165.0 MiB` (`3,171.0 MiB`) \| `0` |
| **100** | `4.8k pkt/s`, `2.6 MiB/s`, `5 sw/s`, `5 lg/s` | `216 µs` / **`0.64 ms`** \| **`8.1 ms`** (`9.1 ms`) \| **`0.14 c`** \| **`23.1 MiB`** (`23.5 MiB`) \| `0` | **`214 µs`** / `0.73 ms` \| `10.3 ms` (`13.3 ms`) \| `0.18 c` \| `149.9 MiB` (`156.6 MiB`) \| `0` | `283 µs` / `0.83 ms` \| `11.5 ms` (`15.3 ms`) \| `0.80 c` \| `420.2 MiB` (`437.4 MiB`) \| `+6` | `329 µs` / `1.32 ms` \| `311.9 ms` (`315.2 ms`) \| `2.03 c` \| `3,200.9 MiB` (`3,207.4 MiB`) \| `0` |
| **200** | `9.5k pkt/s`, `5.2 MiB/s`, `10 sw/s`, `10 lg/s` | **`199 µs`** / **`0.68 ms`** \| **`8.2 ms`** (`9.7 ms`) \| **`0.26 c`** \| **`31.3 MiB`** (`31.9 MiB`) \| `0` | **`199 µs`** / `0.79 ms` \| `10.5 ms` (`15.3 ms`) \| `0.37 c` \| `252.3 MiB` (`261.3 MiB`) \| `0` | `274 µs` / `0.97 ms` \| `11.7 ms` (`17.9 ms`) \| `1.58 c` \| `733.2 MiB` (`771.6 MiB`) \| `+42` | `353 µs` / `1.84 ms` \| `264.7 ms` (`317.6 ms`) \| `2.15 c` \| `3,241.1 MiB` (`3,263.2 MiB`) \| `0` |
| **500** | `23.8k pkt/s`, `12.9 MiB/s`, `25 sw/s`, `25 lg/s` | **`183 µs`** / **`1.41 ms`** \| **`8.3 ms`** (`14.5 ms`) \| **`0.63 c`** \| **`53.9 MiB`** (`55.0 MiB`) \| `-1` | `185 µs` / `1.71 ms` \| `10.7 ms` (`15.7 ms`) \| `1.00 c` \| `562.5 MiB` (`580.7 MiB`) \| `-1` | **FAIL** (`46` HTTP 503 login errors; partial P99 `54.9 ms`, `3.02 c`, `1,923 MiB` HWM) | **FAIL** (`ICE timeout` adding 500p players during ramp-up) |
| **1,000** | `47.6k pkt/s`, `25.8 MiB/s`, `50 sw/s`, `50 lg/s` | **`193 µs`** / **`17.4 ms`** \| **`9.6 ms`** (`20.2 ms`) \| **`1.26 c`** \| **`86.6 MiB`** (`91.1 MiB`) \| `-1` | `216 µs` / `18.9 ms` \| `12.1 ms` (`54.9 ms`) \| `2.19 c` \| `1,068.5 MiB` (`1,094.2 MiB`) \| `-2` | *skipped (failed at 500p)* | *skipped (failed at 500p)* |

Notes:

- **500p failures**: `beacon-proxy` overflows its signaling queue and rejects `46` churn logins with HTTP `503 Service Unavailable` while active RTT P99 climbs to `54.9 ms` (`1,923 MiB` HWM). `WaterdogPE` times out during ICE setup while ramping players from `200` to `500` (`context deadline exceeded`).
- **Memory scaling**: Under continuous ramp-up, all four proxies grow monotonically. `endgate-rattle` scales down to `86 KiB/player` incremental at `1,000` players (`86.6 MiB` Mean RSS, `91.1 MiB` VmHWM, `fd_delta <= 0`), `12.3x` lower than `endgate-cpp` (`1,068.5 MiB`, `1,076 KiB/player`). At `200` players, `beacon-proxy` (`733.2 MiB`) and `WaterdogPE` (`3,241.1 MiB`, default OpenJDK 21 G1GC ergonomics) use `23.4x` and `103.5x` more memory than `endgate-rattle` (`31.3 MiB`).
- **Latency & CPU**: `endgate-rattle` beats `endgate-cpp` on gameplay P99 RTT across all six tiers (`0.64-17.4 ms` vs `0.71-18.9 ms`), leads `1,000`-player P50 (`193` vs `216 µs`) and P95 (`0.93` vs `1.88 ms`), uses `42%` less CPU (`1.26` vs `2.19` cores at `1,000p`), and posts faster switch (`7.3-9.6 ms` P50 vs `9.7-12.1 ms`) and churn login (`16.4-52.5 ms` P99 vs `221.2-270.0 ms`).

---

## How It Works

One Go harness (`benchmark/harness`) runs mock Bedrock clients and two NetherNet backends on `127.0.0.1` around the target proxy subprocess:

```text
BenchClient (N simulated Bedrock 2259 players, pion/webrtc + gophertunnel)
      │  HTTP /v1/join + ICE/DTLS/SCTP (lo only)
      ▼
Proxy Subprocess (endgate-rattle | endgate-cpp | beacon-proxy (Go) | WaterdogPE (Java))
      │  HTTP /v1/join + ICE/DTLS/SCTP
      ▼
MockBackend ("lobby" ID 7, "hub" ID 11)
```

### Unified Mixed Workload (at Tier `N`)

Every player tier runs one realistic production mix scaled proportionally to `N`:

| Role | Share of `N` | Traffic Pattern |
| :--- | :---: | :--- |
| **Active gameplay** (`hub`) | `78-80%` | `20 Hz` staggered bidirectional RTT echo + `20 Hz` `SetActorMotion` verified rewritten `11 -> 7` + `1 Hz` `32 KiB` compressible chunk (~3.5:1 palette pattern). |
| **Server switchers** | `10%` (`min 1`) | Staggered `/server` transfers cycling `lobby <-> hub` every `2.0 s` (`0.5 sw/s` per switcher). |
| **Login/leave churn** | `10%` (`min 1`) | Full NetherNet + Bedrock login to `lobby`, stay `2.0 s`, disconnect, repeat (`0.5 logins/s` per slot). |
| **Slow consumers** (`hub`) | `2%` (`N >= 50`) | Pause reading (`PauseRead()`) for `1.5 s` mid-round under `10 x 32 KiB` incompressible chunks, then resume; verifies zero head-of-line stalling on active players. |
| **Faults & MOTD** | background | `5 Hz` `/v1/join` MOTD probes + `max(1, N/50)` malformed HTTP and `25 ms` half-open ICE/DTLS aborts per second; checks `/proc/<pid>/fd` retention after `1.5 s` settle. |

### Isolation & Warmup

- **CPU split**: Reads `Cpus_allowed_list` from `/proc/self/status`; for `N >= 2` CPUs, pins the proxy to `min(8, max(1, (N + 2) / 3))` cores (`taskset`) and the harness to the rest (`sched_setaffinity`).
- **Continuous ramp-up**: One proxy subprocess starts in a clean temp dir and ramps monotonically across tiers (`10 -> 50 -> 100 -> 200 -> 500 -> 1,000`) by keeping existing players connected and adding new ones, avoiding repeated cold starts and JVM heap-ergonomics noise. A failing tier marks higher tiers `skipped` (override with `-continue-on-fail`).
- **Warmup & harness GC**: On the initial tier, the harness runs a prime burst (10k total packets, min 20/player) plus steady warmup (`2 x 2 s + 500 ms` C2 settle for `WaterdogPE`; `1 x 1.5 s` for native proxies); each subsequent tier runs a `1 s` settle window before `3 x 4 s` measured rounds. The harness sets `debug.SetGCPercent(400)` inside its own process (never inherited by proxy subprocesses) to avoid Go harness GC mark-assist distorting high-`N` P99.

---

## Metrics

Every JSON report records host/baseline metadata plus per-tier proxy measurements (`↑` higher is better, `↓` lower is better):

| JSON Field | Unit | Source / Formula | Meaning |
| :--- | :--- | :--- | :--- |
| `latency.{p50,p95,p99,p999,max}_us` | `µs` `↓` | Median of per-round order stats across 3 rounds (`ceil(p * N) - 1`). | Active gameplay `20 Hz` RTT latency. |
| `extra.switch_latency` / `login_latency` / `motd_latency` | `µs` `↓` | Median of per-round order stats across 3 rounds. | Live `/server` transfer (chart plots `P50`; table shows `P50 (P99)`), churn login, and MOTD probe latency. |
| `max_vm_hwm_mib` | `MiB` `↓` | Max `VmHWM` from `/proc/<pid>/status`. | Process peak resident memory. |
| `median_mean_rss_mib` / `extra.rss_per_conn_kib` | `MiB` / `KiB` `↓` | `100 ms` polled `VmRSS`; `(mean_rss - base_rss) / N`. | Steady-state memory and incremental memory per player. |
| `extra.cpu_util` / `median_cpu_sec` | cores / `s` `↓` | `delta(utime + stime) / CLK_TCK` from `/proc/<pid>/stat`. | Average logical cores used (max `8.0` on 8-core pin) and CPU-sec per round. |
| `throughput_mib_s` / `throughput_pkt_s` | `MiB/s` / `pkt/s` `↑` | Aggregate active uncompressed bytes and packets / total wall sec. | Delivered steady-state throughput. |
| `extra.fd_{before,peak,after,delta}` | count `↓` | Entry count of `/proc/<pid>/fd` before, peak, and `1.5 s` after. | Socket/FD leak check (`delta <= 0` = no leak). |
| `extra.median_{vol,nonvol}_ctxt` | count `↓` | Sum across `/proc/<pid>/task/*/status`. | Voluntary and involuntary context switches per round. |

---

## Reproduce

Requires `linux/amd64`, [Bazelisk](https://github.com/bazelbuild/bazelisk) (Bazel `9.3.1`), Go `1.26+`, plus optional OpenJDK `21` (`waterdogpe`) and C++23 + `cmake`/`ninja`/`uv` (`endgate-cpp`); one command downloads dependencies, builds `endgate.o3` and the harness, and runs all six tiers:

```bash
bazel run //:bench
```

Pass `-- -target endgate-cpp|beacon-proxy|waterdogpe` to test comparison proxies (missing baselines build automatically into `.tools/`), `-tiers 10,50,100` to select tiers, or `-out path.json` to save JSON. Run `bazel run //benchmark:plot` (requires `matplotlib` and `numpy`) to regenerate `assets/benchmark_overview.png` from `benchmark/results/`.

```text
benchmark/
├── BUILD.bazel                         # //benchmark:{bench,endgate,endgate_cpp,beacon,waterdogpe,prepare_baselines,plot}
├── README.md
├── assets/benchmark_overview.png       # 4-panel scaling curve chart
├── baselines/
│   ├── manifest.json                   # Pinned commits, URLs, SHA-256 hashes
│   └── patches/                        # beacon-proxy-offline.patch, endgate-cpp-proto-2259.patch
├── harness/                            # Go module: main, sys, net, proxy, workload.go
└── scripts/                            # run.sh, prepare_baselines.sh, plot.py
```

---

## Pinned Baselines and Environment

Locked in [benchmark/baselines/manifest.json](baselines/manifest.json) and verified at startup (`-verify-baseline=true`):

| Component | Source / Version | Pinned Commit / SHA-256 |
| :--- | :--- | :--- |
| `endgate-rattle` | `//crates/endgate/bin:endgate.o3` | Commit `b050474cb7dc3693d47d6e411320a52fbf6ca2d8` (working tree), bin `65f26bae56005c942f80235d350938c948864640e254602efc28146d2676a266` |
| `endgate-cpp` | `https://github.com/EndstoneMC/endgate` | Commit `0960600cc58fca8ac5a21deb6a2e629067ed14d9`, patch `128a3dc63790845fc0312f5686e1f3cbca45ed14c5b53ef99a781bb2b82406ab`, bin `9e4342c9caa13d5a7cc20f8a4535cf7dd47122fc93f7c55f287dea6d7fa4f481` |
| `beacon-proxy` (Go) | `https://github.com/ezchr/beacon-proxy` | Commit `65172cbce339ecde1cce51707c4cc901c07683dd`, patch `eae91cfb97927117e34d7c37d136d668b6afff07d10d16744f0f0a5b90af34c5`, bin `9282b11d218c8f9dc1cc08f15e9cf77db34d5251ca392fde72ae959854c23183` |
| `WaterdogPE` (Java) | `https://github.com/WaterdogPE/WaterdogPE` | Commit `8f1f54dcffd6fc02f056e4697656c64850018b86` (unmodified, `./gradlew shadowJar -x test`), jar `cc33d44e8280e5876253c8dd24907d30c7d0991b13fe543764818804fa04b100` |
| Toolchains | Rattle `3237c1496`, GCC `16.2.1` + CMake `4.5.2` + Conan `2.36.0`, Go `1.27.5`, OpenJDK `21.0.13.1+2` | Rattle archive `71fce15c5c67...`, compiler `f33002fbf311...`; `endgate-cpp` built `Release` (`-O3`); `go build -buildvcs=false` for harness & `beacon-proxy` |
| Harness libs | `ezchr/gophertunnel@2c5a5c97451b`, `ezchr/go-nethernet@v1.0.29`, `pion/webrtc@v4.2.26` | Bedrock protocol `2259` (`1.26.70`) |
| Host | Intel Core i7-14700HX (28 CPUs), 31 GiB RAM | Linux `7.3.9-1-cachyos` (`x86_64`) |

---

## Custom Adjustments

- **`endgate-cpp`** ([endgate-cpp-proto-2259.patch](baselines/patches/endgate-cpp-proto-2259.patch), 5 files, zero data-plane changes): upstream already pins `bedrock-protocol 0.5.1` (which includes `2259`), so the patch only registers `2259` in `version.h`, adds `2259` command non-terminals in `command/injector.cpp`, and instantiates `StartGame`/`NetworkSettings` handlers for `2259`. Built in `Release` (`-O3`) with Conan/CMake; `endgate.toml` sets `online-mode = false`, `player-info-forwarding-mode = "none"`, `show-max-players = 2000`, `nethernet://` backends, rate limiters `0`, `connection-timeout = 15000`, `read-timeout = 60000`, `log-player-connections = false`, `[metrics] enabled = false`.
- **`beacon-proxy` (Go)** ([beacon-proxy-offline.patch](baselines/patches/beacon-proxy-offline.patch), 6 files, gated behind `BEACON_BENCH_OFFLINE=1`, zero data-plane changes): upstream does not support offline mode, so the patch skips the Xbox Live verifier (`cmd/beacon/{main,network_main}.go`), enables `lo` UDP4 ICE candidates (`internal/bridge/{iceconfig,nnendpoint}.go`), and disables JWT auth (`internal/bridge/{relay,switchsession}.go`). Runs with `BEACON_LOCAL_ONLY=1`, `BEACON_BENCH_OFFLINE=1`, `mode = "relay"`, `show-max-players = 2000`, rate limiters `0`, `compression = "flate"` (threshold `256`), `nethernet-encryption = false`, `library-logins = "off"`, `world-join-nonce = false`, `seamless-switches = true`, `forwarding = "endstone"`, `resource-packs = false`.
- **`WaterdogPE` (Java)** (unmodified source): `config.yml` sets `online_mode: false`, `max_players: 2000`, throttles `-1`, `error_timeout: 0`, `proxy_protocol_whitelisted_ips: [127.0.0.1]`, builtin signaling on `127.0.0.1`, `stun_discovery: false`, `use_fast_transfer: true`, query/stats/error reporting off. Launched with default OpenJDK 21 flags (`java -jar Waterdog.jar`). Receives extended initial C2 warmup (`2 x 2 s + 500 ms` settle). Initial setup transfers 1 player first (`switchPlayersBatched`) to avoid an upstream `EventManager.java:76` cold-init race; measured switches run concurrently.
- **`endgate-rattle`** (unmodified release `//crates/endgate/bin:endgate.o3`): `endgate.toml` sets `online-mode = false`, `show-max-players = 2000`, `login-ratelimit = 0`, `command-rate-limit = 0`, packet-limiter `-1`, `connection-timeout = 15000`, `read-timeout = 60000`, `log-player-connections = false`, `batch-passthrough = true`.
