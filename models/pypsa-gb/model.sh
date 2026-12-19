# PyPSA-GB's side of the contract with workflows/common.sh (sourced by it; not run directly).
#
# Every model under models/<name>/ provides a model.sh that sets:
#   MODEL_WORKDIR    where the model runs (its working copy)
#   MODEL_LOG_DIRS   "src:dest" pairs: model-native log folders (relative to MODEL_WORKDIR) and where
#                    a run keeps the files the job wrote in them (relative to runs/<run_id>/)
#   MODEL_OUTPUTS    a file listing the model-native outputs of one scenario (see outputs.txt)
# and defines:
#   model_setup         prepare the working copy and environment; activate the environment
#   model_provenance    print "key=value" lines recorded in runs/<run_id>/run.json
#   model_after_collect SCENARIO DIR   (optional) after a scenario's outputs are copied to DIR
#
# ESM_ROOT and MODEL_DIR are set by common.sh before sourcing.

source "$MODEL_DIR/UPSTREAM"

MODEL_WORKDIR="$ESM_ROOT/build/PyPSA-GB"
MODEL_LOG_DIRS=(
    "logs:logs/rules"                 # Snakemake rule logs, incl. logs/solve_network_<scenario>.solver.log
    "benchmarks:logs/benchmarks"      # Snakemake benchmark tables (runtime, memory per rule)
    ".snakemake/log:logs/snakemake"   # Snakemake's own log of each invocation
)
MODEL_OUTPUTS="$MODEL_DIR/outputs.txt"

# Our scenarios (overlay/config/studies/esm-gb.yaml), loaded by upstream's studies mechanism.
export PYPSA_GB_STUDIES="${PYPSA_GB_STUDIES:-esm-gb}"   # a job may add upstream studies (cp30.pbs)

model_setup() {
    # Jobs install offline, from the uv cache filled by running setup.sh on a login node:
    # compute nodes may have no (or slow) internet, and a job should not depend on it.
    # Submit with `qsub -v UV_OFFLINE=0 ...` to allow downloads in the job.
    UV_OFFLINE="${UV_OFFLINE:-1}" "$MODEL_DIR/setup.sh"
    # shellcheck disable=SC1091
    source "$MODEL_DIR/.venv/bin/activate"
    python -c "import pypsa, linopy; print(f'PyPSA {pypsa.__version__}, linopy {linopy.__version__}')"
    pypsa_gb_check_resources
}

# PyPSA-GB passes networks between rules as pickles, which only load under the PyPSA version that
# wrote them, and Snakemake does not notice a version change. So the version that built
# resources/network and resources/market is recorded in resources/.pypsa_version; when the active
# version differs (or is unknown), both folders are moved to resources/stale/pypsa-<old>_<time>/
# and rebuilt. Nothing is deleted: remove the stale folder by hand once it is not needed.
# Weather cutouts, renewable profiles and other PyPSA-free inputs are kept.
pypsa_gb_check_resources() {
    local res="$MODEL_WORKDIR/resources" stamp="$MODEL_WORKDIR/resources/.pypsa_version" current old dest d
    current="$(python -c 'import pypsa; print(pypsa.__version__)')"
    old="$(cat "$stamp" 2>/dev/null || echo unknown)"
    if [[ "$old" != "$current" ]]; then
        dest="$res/stale/pypsa-${old}_$(date -u +%Y%m%dT%H%M%SZ)"
        for d in network market; do
            if [[ -d "$res/$d" ]] && [[ -n "$(ls -A "$res/$d")" ]]; then
                mkdir -p "$dest"
                mv "$res/$d" "$dest/"
                echo ">> resources/$d was built with PyPSA $old, not $current: moved to ${dest#"$MODEL_WORKDIR/"}/"
            fi
        done
    fi
    mkdir -p "$res"
    echo "$current" > "$stamp"
}

model_provenance() {
    echo "upstream_url=$UPSTREAM_URL"
    echo "upstream_ref=$UPSTREAM_REF"
    echo "patched_head=$(git -C "$MODEL_WORKDIR" rev-parse HEAD)"
    git -C "$MODEL_WORKDIR" log --reverse --format='patch=%s' "$UPSTREAM_REF"..HEAD
    echo "studies=$PYPSA_GB_STUDIES"
    echo "pypsa_version=$(python -c 'import pypsa; print(pypsa.__version__)' 2>/dev/null)"
    echo "uv_lock_sha256=$(sha256sum "$MODEL_DIR/uv.lock" | cut -d' ' -f1)"
}

# After a scenario's outputs are collected:
#  - write its leakage declarations (observed data fed into the run, resolved from the exact config
#    used) to <dir>/observed_inputs.json; esm-score refuses to score without them;
#  - keep the small run summary in the repo (resources/analysis/ commits only *_summary.json).
model_after_collect() {
    local scenario="$1" dir="$2"
    (cd "$MODEL_WORKDIR" && python "$MODEL_DIR/declare_inputs.py" "$scenario" "$dir/observed_inputs.json") \
        || echo "!! could not write observed-input declarations for $scenario" >&2
    local summary="$dir/resources/analysis/${scenario}_summary.json"
    if [[ -f "$summary" ]]; then
        mkdir -p "$ESM_ROOT/resources/analysis"
        cp "$summary" "$ESM_ROOT/resources/analysis/"
    fi
}
