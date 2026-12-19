#!/usr/bin/env bash
# Fetch observed data (raw API responses) into $ESM_DATA_DIR/observed/ (default <repo>/data).
# Needs internet: run it on a login node, not as a PBS job. Resumable: re-run with the same
# VERSION and only missing chunks are fetched. Writes coverage.csv (gaps are listed, never filled).
#
#   workflows/fetch_observed.sh                                   # ELEXON 2019-2025, version = today
#   START=2026-01-01 END=2026-07-01 VERSION=2026-12-17 workflows/fetch_observed.sh
#   DATASETS="FUELHH MID" workflows/fetch_observed.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
START="${START:-2019-01-01}"
END="${END:-2026-01-01}"
VERSION="${VERSION:-$(date -u +%F)}"
args=()
for d in ${DATASETS:-}; do args+=(-d "$d"); done

export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-300}" UV_LINK_MODE="${UV_LINK_MODE:-copy}"
uv sync --locked --project "$ROOT" --extra prophet
mkdir -p "${ESM_DATA_DIR:-$ROOT/data}"
log="${ESM_DATA_DIR:-$ROOT/data}/fetch_elexon_${VERSION}.log"
echo ">> logging to $log"
uv run --project "$ROOT" esm-fetch-elexon "$START" "$END" --version "$VERSION" "${args[@]}" 2>&1 | tee -a "$log"
