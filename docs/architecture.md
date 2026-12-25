# Architecture

## Layer diagram

![endgate-rattle layered crate architecture](assets/architecture.svg)

## Interaction flow

![Client, Proxy, Server, and Plugin interaction flow](assets/interaction-flow.svg)

## Build and verification commands

```shell
bazel build :endgate          # Release build (-O3, x86-64-v3, proved=True, whole_program=True)
bazel run :dev                # Local development build (proved=False)
bazel test :all               # All 20 unit, kernel replay, E2E, and packet-capture replay tests
bazel run :stress             # Core throughput and crypto stress tests
bazel run :plugin_stress      # Plugin host and Endstone 1023 bridge stress test
bazel run :benchmark          # Comparative multi-player benchmark
```
