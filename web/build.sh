#!/usr/bin/env bash
# Builds web/dist on this machine, as the Docker image does: the WebAssembly in
# the emsdk image, then the worker bundled with bun.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$here/.cache" "$here/dist"
docker run --rm -u "$(id -u):$(id -g)" -v "$here:/web" -e CACHE=/web/.cache emscripten/emsdk:3.1.74 \
  bash /web/build-wasm.sh /web/dist/wasm 2>&1 | grep -v -e warning -e '^ *[0-9]* |' -e '^ *|' -e 'note:' -e 'generated\.' || true
cd "$here" && bun run bundle
ls -la "$here/dist" "$here/dist/wasm"
