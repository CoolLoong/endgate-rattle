---
paths:
  - "Dockerfile"
  - ".dockerignore"
  - ".github/workflows/**"
---

# Docker and CI

- Build gates: container builds and CI verify zero `.axioms` files first, then run `bazel test :all` and `bazel build :endgate` (`-O3`, `x86-64-v3`, `proved=True`). Mount cache settings through a temporary `user.bazelrc` file and keep `.bazelrc` unchanged.
- Toolchain dependencies: the builder stage requires `binutils` (`objcopy`), `build-essential`, `python3`, `zstd`, and Bazelisk matching `.bazelversion`. Keep the runtime image minimal (`ca-certificates`, `tzdata`, non-root `endgate` user with UID 1000, `/data` volume, and `STOPSIGNAL SIGTERM`).
- Release tag check: `PROXY_VERSION_STR` in `crates/endgate_kernel/src/kernel.rt` and the version in `MODULE.bazel` must match, and release tags must match `v<version>`.
