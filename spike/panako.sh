#!/usr/bin/env bash
# Panako with the spike's settings: the tempo-robust strategy, its database
# and fingerprint cache in spike/work, and a thread per core but a few.
here="$(cd "$(dirname "$0")" && pwd)"
cmd="$1"; shift
exec "$here/run.sh" "$cmd" STRATEGY=panako AVAILABLE_PROCESSORS=12 \
  PANAKO_LMDB_FOLDER=/work/dbs/panako_db PANAKO_CACHE_FOLDER=/work/dbs/panako_cache "$@"
