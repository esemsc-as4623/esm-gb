#!/usr/bin/env bash
# Build the working copy of PyPSA-GB in build/PyPSA-GB (at the esm-gb repo root):
#   1. clone upstream (first run only)
#   2. reset its tracked files to the commit pinned in ./UPSTREAM
#   3. apply every patch in ./patches, in order, as commits on branch 'patched'
#   4. link every file in ./overlay into the clone at the same relative path
#   5. install the Python environment from uv.lock into ./.venv
#
# Safe to re-run. Upstream's untracked and ignored files (downloaded data,
# weather cutouts, resources/, results) are kept. It refuses to run if the
# clone holds commits or edits that are not yet saved in ./patches.
#
# Usage: models/pypsa-gb/setup.sh           normal use
#        FORCE=1 models/pypsa-gb/setup.sh   discard unsaved changes in build/PyPSA-GB
#        SKIP_UV=1 ...                      skip step 5
set -euo pipefail

MODEL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$MODEL_DIR/../.." && pwd)"
source "$MODEL_DIR/UPSTREAM"
UPSTREAM_DIR="${UPSTREAM_DIR:-$ROOT_DIR/build/PyPSA-GB}"
shopt -s nullglob
PATCHES=("$MODEL_DIR"/patches/*.patch)

if [[ ! -d "$UPSTREAM_DIR/.git" ]]; then
    echo ">> Cloning $UPSTREAM_URL"
    git clone --quiet "$UPSTREAM_URL" "$UPSTREAM_DIR"
fi
cd "$UPSTREAM_DIR"
git am --abort >/dev/null 2>&1 || true

# Fetch only when the pinned commit isn't here yet (e.g. after moving the pin).
if ! git cat-file -e "${UPSTREAM_REF}^{commit}" 2>/dev/null; then
    echo ">> Fetching upstream to find $UPSTREAM_REF"
    git fetch --tags origin
fi

# Tracked files that upstream's workflow itself rewrites while it runs (caches). They are data, not
# code edits: kept across the reset below instead of blocking it. Add a path here only if a rule
# writes it; anything else that changes is still an unsaved edit.
RUNTIME_CACHES=(
    data/generators/postcode_cache.csv   # postcode geocoder (scripts/utilities/postcode_geocoder.py)
)
CACHE_KEEP="$ROOT_DIR/build/.runtime-caches-pypsa-gb"
rm -rf "$CACHE_KEEP"
for f in "${RUNTIME_CACHES[@]}"; do
    if [[ -n "$(git status --porcelain --untracked-files=no -- "$f")" ]]; then
        mkdir -p "$CACHE_KEEP/$(dirname "$f")"
        cp -p "$f" "$CACHE_KEEP/$f"
        git checkout --quiet -- "$f"
        echo ">> Keeping the run-time cache $f across the reset"
    fi
done

if [[ "${FORCE:-0}" != 1 ]]; then
    if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
        echo "!! build/PyPSA-GB has uncommitted edits to upstream files:" >&2
        git status --short --untracked-files=no >&2
        echo "   Commit them there and run export-patches.sh, or re-run with FORCE=1 to discard them." >&2
        exit 1
    fi
    # Commits on the 'patched' branch that aren't in patches/ (compared by content).
    unsaved=""
    if git rev-parse --verify --quiet patched >/dev/null; then
        saved=""
        if ((${#PATCHES[@]})); then
            saved=$(cat "${PATCHES[@]}" | git patch-id --stable | cut -d' ' -f1)
        fi
        for c in $(git rev-list --no-merges "$UPSTREAM_REF"..patched); do
            id=$(git show "$c" | git patch-id --stable | cut -d' ' -f1)
            [[ -z "$id" ]] || grep -qx "$id" <<<"$saved" || unsaved+="$(git log -1 --format='   %h %s' "$c")"$'\n'
        done
    fi
    if [[ -n "$unsaved" ]]; then
        echo "!! build/PyPSA-GB has commits that are not saved in patches/:" >&2
        printf '%s' "$unsaved" >&2
        echo "   Run export-patches.sh first, or re-run with FORCE=1 to discard them." >&2
        exit 1
    fi
fi

echo ">> Resetting upstream files to $UPSTREAM_REF (branch 'patched')"
git checkout --quiet --force -B patched "$UPSTREAM_REF"

if ((${#PATCHES[@]})); then
    echo ">> Applying ${#PATCHES[@]} patches"
    # A fixed committer identity, so this works on machines with no git config.
    git -c user.name="esm-gb setup" -c user.email="setup@esm-gb.invalid" \
        am --quiet --3way "${PATCHES[@]}"
fi
git log --oneline --no-decorate "$UPSTREAM_REF"..HEAD | sed 's/^/   /'

# Put the kept caches back (they show as modified again, which the next setup handles the same way).
if [[ -d "$CACHE_KEEP" ]]; then
    (cd "$CACHE_KEEP" && find . -type f -print0) | while IFS= read -r -d '' f; do cp -p "$CACHE_KEEP/$f" "$f"; done
    rm -rf "$CACHE_KEEP"
fi

# Overlay: files upstream must find in its own tree but that are wholly ours
# (e.g. our scenario study). They are linked, never copied, so editing them here
# takes effect at once. An overlay file may not replace an upstream file: that is a patch.
echo ">> Linking overlay files"
while IFS= read -r -d '' src; do
    rel="${src#"$MODEL_DIR/overlay/"}"
    if git ls-files --error-unmatch -- "$rel" >/dev/null 2>&1; then
        echo "!! overlay/$rel would replace an upstream file; change upstream files with a patch." >&2
        exit 1
    fi
    mkdir -p "$(dirname "$rel")"
    ln -sfn "$src" "$rel"
    echo "   $rel"
done < <(find "$MODEL_DIR/overlay" -type f -print0 | sort -z)

if [[ "${SKIP_UV:-0}" != 1 ]]; then
    echo ">> Syncing Python environment ($MODEL_DIR/.venv) from uv.lock"
    # Shared-filesystem / HPC defaults (each can be overridden from the environment):
    # a slow network should retry, not fail after 30 s; and the uv cache usually sits on a
    # different filesystem from the venv (GPFS), where hardlinking fails, so copy instead.
    export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-300}"
    export UV_HTTP_RETRIES="${UV_HTTP_RETRIES:-5}"
    export UV_LINK_MODE="${UV_LINK_MODE:-copy}"
    # Wheels downloaded before a failure stay in the uv cache, so each attempt starts further on.
    for attempt in 1 2 3; do
        uv sync --locked --project "$MODEL_DIR" && break
        if ((attempt == 3)); then
            echo "!! uv sync failed 3 times. On a compute node without internet, run" >&2
            echo "   models/pypsa-gb/setup.sh once on a login node first; jobs then install offline." >&2
            exit 1
        fi
        echo "   uv sync failed (attempt $attempt/3); retrying in 10 s" >&2
        sleep 10
    done
fi

echo ">> Ready: $UPSTREAM_DIR"
