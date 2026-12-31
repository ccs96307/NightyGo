#!/usr/bin/env bash
# Rebuild the static browser KataGo engine shipped with NightyGo.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KATAGO_REF="d5ad1c0423dba989c60a2f06b1848e7eec2b5941"
SOURCE_DIR="${KATAGO_WEBGPU_DIR:-${TMPDIR:-/tmp}/nightygo-katago-webgpu}"
SDK="${EMSDK_DIR:-${EMSDK:-}}"
if [[ -z "$SDK" || ! -f "$SDK/emsdk_env.sh" ]]; then
  echo 'Set EMSDK_DIR (or EMSDK) to an installed Emscripten SDK.' >&2; exit 2
fi
if [[ ! -f "$SOURCE_DIR/scripts/build-eval.sh" ]]; then
  git clone --filter=blob:none https://github.com/saigo-online/katago-webgpu.git "$SOURCE_DIR"
fi
git -C "$SOURCE_DIR" checkout --detach "$KATAGO_REF"
# Later patches edit some of the same lines as earlier ones. Construct them
# from the pinned file on each build, accepting only known source revisions
# before copying the result back into the engine checkout.
patch_dir="$(mktemp -d)"
trap 'rm -rf "$patch_dir"' EXIT
source_file=cpp/kataeval/kataeval.cpp
mkdir -p "$patch_dir/cpp/kataeval"
git -C "$SOURCE_DIR" show "$KATAGO_REF:$source_file" > "$patch_dir/$source_file"
known_revision=0
for patch in "$ROOT/scripts/katago-browser-eval.patch" "$ROOT/scripts/katago-browser-position.patch" "$ROOT/scripts/katago-browser-search.patch" "$ROOT/scripts/katago-browser-search-values.patch" "$ROOT/scripts/katago-browser-batch.patch" "$ROOT/scripts/katago-browser-rows.patch"; do
  if cmp -s "$patch_dir/$source_file" "$SOURCE_DIR/$source_file"; then known_revision=1; fi
  (cd "$patch_dir" && patch --batch --silent -p1 < "$patch")
done
if ! cmp -s "$patch_dir/$source_file" "$SOURCE_DIR/$source_file"; then
  if [[ "$known_revision" != 1 ]]; then
    echo "KataGo source has local edits in $source_file; use a clean KATAGO_WEBGPU_DIR." >&2
    exit 2
  fi
  cp "$patch_dir/$source_file" "$SOURCE_DIR/$source_file"
fi
# Apply the GPU fixes and enable the upstream NN and search sources in one worker.
for engine_patch in "$ROOT/scripts/katago-browser-weights.patch" "$ROOT/scripts/katago-browser-gpu-limits.patch" "$ROOT/scripts/katago-browser-single-worker.patch" "$ROOT/scripts/katago-browser-transformer.patch"; do
  if ! git -C "$SOURCE_DIR" apply --reverse --check "$engine_patch" 2>/dev/null; then
    git -C "$SOURCE_DIR" apply "$engine_patch"
  fi
done
cp "$ROOT/scripts/katago-browser-position.inc" "$SOURCE_DIR/cpp/kataeval/nightygo-position.inc"
cp "$ROOT/scripts/katago-browser-search.inc" "$SOURCE_DIR/cpp/kataeval/nightygo-search.inc"
cp "$ROOT/scripts/katago-browser-kata-search.inc" "$SOURCE_DIR/cpp/kataeval/nightygo-kata-search.inc"
# Setup provides the same analysis-mode defaults as the native JSON engine.
echo program/setup.cpp > "$SOURCE_DIR/cpp/kataeval/nightygo-sources.txt"
# Match the 2–25 board sizes accepted by the SGF editor.
sed -i 's/CFLAGS=( -O2 /CFLAGS=( -DCOMPILE_MAX_BOARD_LEN=25 -O2 /' "$SOURCE_DIR/scripts/build-eval.sh"
if [[ ! -f "${EIGEN3_INCLUDE_DIR:-/usr/include/eigen3}/Eigen/Dense" ]]; then
  echo 'Install Eigen 3 headers (for example: apt install libeigen3-dev).' >&2; exit 2
fi
# Emscripten 7 requires em++ for the Dawn/WebGPU final link. Upstream currently
# uses emcc; patch only this disposable checkout and keep the pinned source intact.
sed -i 's/^emcc "${OBJS\[@\]}"/em++ "${OBJS[@]}"/' "$SOURCE_DIR/scripts/build-eval.sh"
# WebGPU suspends the recursive KataGo playout at a leaf. Asyncify saves that
# call chain in a separate buffer; its default 4 KiB overflows on deep lines.
sed -i 's/-sASYNCIFY -sALLOW_MEMORY_GROWTH/-sASYNCIFY -sASYNCIFY_STACK_SIZE=1048576 -sALLOW_MEMORY_GROWTH/' "$SOURCE_DIR/scripts/build-eval.sh"
# A failed compilation must not be mistaken for a successful build from old output.
rm -f "$SOURCE_DIR/web/demo/kataeval.js" "$SOURCE_DIR/web/demo/kataeval.wasm"
set +e
NIGHTYGO_SINGLE_WORKER=1 EMSDK_DIR="$SDK" B5_NET= B20_NET= B18_NET= bash "$SOURCE_DIR/scripts/build-eval.sh"
build_status=$?
set -e
if [[ "$build_status" -ne 0 && ( ! -s "$SOURCE_DIR/web/demo/kataeval.js" || ! -s "$SOURCE_DIR/web/demo/kataeval.wasm" ) ]]; then
  echo "KataGo engine build failed with status $build_status and did not produce both output files." >&2
  exit "$build_status"
fi
if [[ "$build_status" -ne 0 ]]; then
  echo "KataGo engine outputs are present; upstream ended with status $build_status after optional demo model bundling." >&2
fi
mkdir -p "$ROOT/web/assets/engine"
cp "$SOURCE_DIR/web/demo/kataeval.js" "$SOURCE_DIR/web/demo/kataeval.wasm" "$ROOT/web/assets/engine/"
cp "$SOURCE_DIR/LICENSE" "$ROOT/web/assets/engine/UPSTREAM-LICENSE"
echo "Built NightyGo web engine from saigo-online/katago-webgpu@$KATAGO_REF"
