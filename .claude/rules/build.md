---
paths:
  - "BUILD.bazel"
  - "MODULE.bazel"
  - ".bazelrc"
  - "user.bazelrc"
  - "bazel/**"
  - "**/BUILD.bazel"
---

# Build

- Cache isolation: project crates and tests load rules from `//bazel:defs.bzl` (which adds `no-cache`). `@rattle_ds` loads from `@rattle//bazel:rules.bzl`. Keep the `.tests`/`.dev` tag patch in `MODULE.bazel`. Put `--disk_cache` in the untracked `user.bazelrc` using an absolute path (Bazel does not expand `~/`).
- Release and development targets: `:endgate` (`endgate.o3`) keeps `o3 = True`, `processor = "x86-64-v3"`, `proved = True`, `fallback = False`, and `whole_program = True`. `:dev` keeps `proved = False` and `tags = ["manual"]`.
- Test suite: name the root `test_suite` target `all_tests` (naming it `all` collides with the `:all` wildcard). Register new automated tests in root `BUILD.bazel` `all_tests`; keep stress tests and benchmarks tagged `manual`.
- Rule check: after editing Bazel rules, run `bazel aquery` to verify project targets carry `no-cache` and `@rattle` targets omit it.
