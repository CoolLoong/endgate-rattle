---
paths:
  - "test/**"
  - "crates/**/tests/**"
  - "benchmark/**"
---

# Testing and benchmarks

- Layout and policy: write tests only when explicitly requested. Place pure library tests in `crates/<crate>/tests/`, shared fixtures in `test/kit/`, and E2E, packet-replay, and stress tests in `test/cases/`. Declare automated tests with `endgate_test`, register them in root `all_tests`, and keep stress tests tagged `manual`.
- Benchmarks: edit `benchmark/{results,assets,README.md,scripts/plot.py}` only when explicitly requested. Run performance comparisons with the proved `-O3` build on the same host with identical CPU pinning, taking the median of 3 runs.
