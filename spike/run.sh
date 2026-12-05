#!/usr/bin/env bash
# Runs Panako in the spike container, with a music library, a folder of mixes
# and the platform's masters mounted read-only, and its database in spike/work.
# The folders come from ../.env (LIBRARY_DIR, MIXES_DIR, PLATFORM_MEDIA_DIR).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
set -a; [ -f "$here/../.env" ] && . "$here/../.env"; set +a
: "${LIBRARY_DIR:?set LIBRARY_DIR in .env}" "${MIXES_DIR:?set MIXES_DIR in .env}"
media="$(cd "$here/.." && cd "${PLATFORM_MEDIA_DIR:-../podnoms-platform/media}" && pwd)"
exec docker run --rm -i --user "$(id -u):$(id -g)" -e HOME=/work -e JAVA_TOOL_OPTIONS="-Dfile.encoding=UTF8 -Duser.home=/work" \
  -v "$here/work:/work" \
  -v "$LIBRARY_DIR:/library:ro" \
  -v "$MIXES_DIR:/mixes:ro" \
  -v "$media/masters:/masters:ro" \
  -w /work podnoms-fingerprint panako "$@"
