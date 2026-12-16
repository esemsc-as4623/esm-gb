#!/usr/bin/env bash
# Save the commits on build/PyPSA-GB's 'patched' branch back into ./patches.
# Run this after committing a change in build/PyPSA-GB, then commit patches/ in esm-gb.
set -euo pipefail

MODEL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$MODEL_DIR/../.." && pwd)"
source "$MODEL_DIR/UPSTREAM"
UPSTREAM_DIR="${UPSTREAM_DIR:-$ROOT_DIR/build/PyPSA-GB}"
cd "$UPSTREAM_DIR"

if [[ "$(git branch --show-current)" != patched ]]; then
    echo "!! build/PyPSA-GB is not on the 'patched' branch; run models/pypsa-gb/setup.sh first." >&2
    exit 1
fi
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
    echo "!! Uncommitted edits in build/PyPSA-GB; commit them first:" >&2
    git status --short --untracked-files=no >&2
    exit 1
fi

rm -f "$MODEL_DIR"/patches/*.patch
mkdir -p "$MODEL_DIR/patches"
# --zero-commit, --no-signature and --no-numbered keep the files stable, so re-exporting an
# unchanged series gives no diff in this repo.
git format-patch --quiet --no-signature --zero-commit --no-numbered \
    -o "$MODEL_DIR/patches" "$UPSTREAM_REF"..patched
git -C "$ROOT_DIR" status --short -- "$MODEL_DIR/patches"
