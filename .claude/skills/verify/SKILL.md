---
name: verify
description: Verifies endgate-rattle changes with zero-axiom check, Bazel tests, proved -O3 build, and optional stress or cache checks. Use when asked to verify, test, or validate a change.
---

# Verify

1. Verify zero axioms: `find crates test -name '*.axioms'` prints nothing.
2. Run all tests: `bazel test :all` (add `--nocache_test_results` for timing or concurrency changes); all 20 tests must pass.
3. Build the proved release binary: `bazel build :endgate` exits with code 0.
4. Run extra checks based on changed files:
   - Crypto, formats, network, or shell hot path: run `bazel run //test/cases/stress:stress` and confirm `STRESS_ALL_PASSED` with `< 5%` throughput regression.
   - Control plane or `python/`: run `bazel run //test/cases/plugin_stress:plugin_stress` and confirm `PLUGIN_STRESS_ALL_PASSED`.
   - Bazel build rules: run `bazel aquery` to confirm project targets carry `no-cache` and `@rattle` targets omit it.
