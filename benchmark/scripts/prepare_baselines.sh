#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  echo "benchmark baselines only support linux/amd64 (got $(uname -s)/$(uname -m))" >&2
  exit 1
fi

ROOT="${BUILD_WORKSPACE_DIRECTORY:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
BASELINES_JSON="$ROOT/benchmark/baselines/manifest.json"
CHECK_ONLY=0
TARGETS=()

for arg in "$@"; do
  case "$arg" in
    --check) CHECK_ONLY=1 ;;
    all) TARGETS+=("endgate-cpp" "waterdogpe" "beacon-proxy") ;;
    endgate-cpp|waterdogpe|beacon-proxy) TARGETS+=("$arg") ;;
    *)
      echo "usage: $0 [--check] [all|endgate-cpp|waterdogpe|beacon-proxy]" >&2
      exit 2
      ;;
  esac
done

if [[ ${#TARGETS[@]} -eq 0 ]]; then
  TARGETS=("endgate-cpp" "waterdogpe" "beacon-proxy")
fi

read_field() {
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1]))["targets"][sys.argv[2]]; print(d.get(sys.argv[3],""))' \
    "$BASELINES_JSON" "$1" "$2"
}

current_commit() {
  local dir="$1"
  if [[ -f "$dir/.baseline-commit" ]]; then
    tr -d '[:space:]' < "$dir/.baseline-commit"
  elif [[ -d "$dir/.git" ]]; then
    git -C "$dir" rev-parse HEAD 2>/dev/null || true
  fi
}

prepare_one() {
  local name="$1"
  local commit archive_url patch_rel patch_sha build_cmd workdir_rel bin_rel
  commit="$(read_field "$name" commit)"
  archive_url="$(read_field "$name" archive_url)"
  patch_rel="$(read_field "$name" patch)"
  patch_sha="$(read_field "$name" patch_sha256)"
  build_cmd="$(read_field "$name" build_cmd)"
  workdir_rel="$(read_field "$name" workdir)"
  bin_rel="$(read_field "$name" binary)"

  local workdir="$ROOT/$workdir_rel"
  local bin_path="$ROOT/$bin_rel"

  if [[ -n "$patch_rel" ]]; then
    local actual_patch_sha
    actual_patch_sha="$(sha256sum "$ROOT/$patch_rel" | awk '{print $1}')"
    if [[ "$actual_patch_sha" != "$patch_sha" ]]; then
      echo "[$name] patch sha256 mismatch: expected $patch_sha got $actual_patch_sha" >&2
      exit 1
    fi
  fi

  local got_commit
  got_commit="$(current_commit "$workdir")"
  if [[ "$got_commit" == "$commit" && -f "$bin_path" ]]; then
    local bin_sha
    bin_sha="$(sha256sum "$bin_path" | awk '{print $1}')"
    echo "[$name] baseline OK: commit=$commit sha256=$bin_sha"
    return 0
  fi

  if [[ "$CHECK_ONLY" -eq 1 ]]; then
    echo "[$name] baseline missing or mismatched: expected commit=$commit binary=$bin_path (got commit=${got_commit:-none})" >&2
    exit 1
  fi

  echo "[$name] fetching pinned commit $commit..."
  local tmpdir
  tmpdir="$(mktemp -d)"
  trap 'rm -rf "$tmpdir"' RETURN
  curl -fsSL "$archive_url" -o "$tmpdir/src.tar.gz"
  mkdir -p "$tmpdir/extracted"
  tar -xzf "$tmpdir/src.tar.gz" -C "$tmpdir/extracted" --strip-components=1
  rm -rf "$workdir"
  mkdir -p "$(dirname "$workdir")"
  mv "$tmpdir/extracted" "$workdir"

  if [[ -n "$patch_rel" ]]; then
    patch -d "$workdir" -p1 < "$ROOT/$patch_rel"
  fi
  printf '%s\n' "$commit" > "$workdir/.baseline-commit"

  echo "[$name] building ($build_cmd)..."
  (cd "$workdir" && bash -c "$build_cmd")

  if [[ ! -f "$bin_path" ]]; then
    echo "[$name] expected binary not produced: $bin_path" >&2
    exit 1
  fi
  local bin_sha
  bin_sha="$(sha256sum "$bin_path" | awk '{print $1}')"
  echo "[$name] built OK: commit=$commit sha256=$bin_sha"
}

for t in "${TARGETS[@]}"; do
  prepare_one "$t"
done
