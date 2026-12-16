#!/usr/bin/env bash
# Build the working copy of PyPSA-GB in build/PyPSA-GB:
#   1. clone upstream (first run only)
#   2. reset its tracked files to the commit pinned in ./UPSTREAM
#   3. apply every patch in ./patches, in order, as commits on branch 'patched'
#   4. install the Python environment from uv.lock into ./.venv
#
# Safe to re-run. Upstream's untracked and ignored files (downloaded data,
# weather cutouts, resources/, results) are kept. It refuses to run if the
# clone holds commits or edits that are not yet saved in ./patches.
#
# Usage: ./setup.sh           normal use
#        FORCE=1 ./setup.sh   discard unsaved changes in build/PyPSA-GB
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$REPO_DIR/UPSTREAM"
UPSTREAM_DIR="${UPSTREAM_DIR:-$REPO_DIR/build/PyPSA-GB}"
shopt -s nullglob
PATCHES=("$REPO_DIR"/patches/*.patch)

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

if [[ "${FORCE:-0}" != 1 ]]; then
    if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
        echo "!! build/PyPSA-GB has uncommitted edits to upstream files:" >&2
        git status --short --untracked-files=no >&2
        echo "   Commit them there and run ./export-patches.sh, or re-run with FORCE=1 to discard them." >&2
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
        echo "   Run ./export-patches.sh first, or re-run with FORCE=1 to discard them." >&2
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

if [[ "${SKIP_UV:-0}" != 1 ]]; then
    echo ">> Syncing Python environment (.venv) from uv.lock"
    uv sync --locked --project "$REPO_DIR"
fi

echo ">> Ready: $UPSTREAM_DIR"
