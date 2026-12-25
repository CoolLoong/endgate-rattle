#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  echo "benchmark only supports linux/amd64 (got $(uname -s)/$(uname -m))" >&2
  exit 1
fi

ROOT="${BUILD_WORKSPACE_DIRECTORY:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
HARNESS_DIR="$ROOT/benchmark/harness"
BENCH_BIN="$ROOT/target/benchmark/bench-nethernet"

TARGET="endgate-rattle"
args=("$@")
for ((i=0; i<${#args[@]}; i++)); do
  case "${args[$i]}" in
    -target|--target)
      if (( i + 1 < ${#args[@]} )); then
        TARGET="${args[$((i + 1))]}"
      fi
      ;;
    -target=*|--target=*)
      TARGET="${args[$i]#*=}"
      ;;
  esac
done

if [[ "$TARGET" == "endgate-cpp" || "$TARGET" == "waterdogpe" || "$TARGET" == "beacon-proxy" ]]; then
  "$ROOT/benchmark/scripts/prepare_baselines.sh" --check "$TARGET" >/dev/null 2>&1 || \
    "$ROOT/benchmark/scripts/prepare_baselines.sh" "$TARGET"
fi

need_build=0
if [[ ! -x "$BENCH_BIN" ]]; then
  need_build=1
else
  for f in "$HARNESS_DIR"/*.go "$HARNESS_DIR/go.mod" "$HARNESS_DIR/go.sum"; do
    if [[ "$f" -nt "$BENCH_BIN" ]]; then
      need_build=1
      break
    fi
  done
fi

if [[ "$need_build" -eq 1 ]]; then
  mkdir -p "$(dirname "$BENCH_BIN")"
  (cd "$HARNESS_DIR" && go build -buildvcs=false -o "$BENCH_BIN" .)
fi

ENDGATE_BIN=""
if [[ -f "$ROOT/target/bazel-bin/crates/endgate_bin/endgate.o3" ]]; then
  ENDGATE_BIN="$ROOT/target/bazel-bin/crates/endgate_bin/endgate.o3"
elif [[ -n "${RUNFILES_DIR:-}" && -f "$RUNFILES_DIR/_main/crates/endgate_bin/endgate.o3" ]]; then
  ENDGATE_BIN="$RUNFILES_DIR/_main/crates/endgate_bin/endgate.o3"
elif [[ -f "$0.runfiles/_main/crates/endgate_bin/endgate.o3" ]]; then
  ENDGATE_BIN="$0.runfiles/_main/crates/endgate_bin/endgate.o3"
fi

EXTRA_ARGS=()
if [[ -n "$ENDGATE_BIN" ]]; then
  EXTRA_ARGS+=("-endgate-rattle" "$ENDGATE_BIN")
fi

cd "$ROOT"
exec "$BENCH_BIN" "${EXTRA_ARGS[@]}" "$@"
