# Shared setup for esm-gb jobs. Source it from a PBS job script, then call esm_init:
#
#   source "$PBS_O_WORKDIR/workflows/common.sh"
#   esm_init pypsa-gb                 # run dir, logging, job lock, licence, model setup
#   cd "$MODEL_WORKDIR"
#   snakemake --config scenario=X --cores "$ESM_NCPUS"
#   esm_collect_outputs X [NAME]      # copy X's model-native outputs to outputs/<NAME, default X>/
#
# Each job gets one run directory, $ESM_RUNS_DIR/<run_id>/ (default runs/, gitignored):
#
#   run.json              provenance: job, host, esm-gb commit, model pin + patches, timing, exit code
#   job.log               everything the job printed (stdout + stderr)
#   logs/                 model-native logs the job wrote (per model.sh MODEL_LOG_DIRS), e.g. for PyPSA-GB
#     rules/                Snakemake rule logs and solver logs
#     benchmarks/           Snakemake benchmark tables
#     snakemake/            Snakemake's own logs
#   outputs/<scenario>/   model-native outputs of each scenario (per the model's outputs.txt)
#
# plus $ESM_RUNS_DIR/index.tsv, one line per finished job. Job scripts may add their own
# folders (runtime.pbs adds runtime/). Logs are collected on exit, also when the job fails.
#
# Environment (optional): ESM_RUNS_DIR (where runs go), ESM_RUN_LABEL (default: PBS job name).

ESM_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ESM_RUNS_DIR="${ESM_RUNS_DIR:-$ESM_ROOT/runs}"
# CPUs: what the job asked PBS for (Resource_List.ncpus), else $NCPUS, else 4. $NCPUS alone is not
# reliable: on some PBS setups it follows ompthreads and is 1 whatever ncpus was requested.
_esm_pbs_ncpus() {
    [[ -n "${PBS_JOBID:-}" ]] && command -v qstat >/dev/null || return 0
    qstat -f "$PBS_JOBID" 2>/dev/null | awk -F' = ' '/Resource_List.ncpus/ {print $2; exit}'
}
ESM_NCPUS="$(_esm_pbs_ncpus)"; ESM_NCPUS_FROM="qstat Resource_List.ncpus"
if [[ -z "$ESM_NCPUS" ]]; then
    if [[ -n "${NCPUS:-}" ]]; then ESM_NCPUS="$NCPUS"; ESM_NCPUS_FROM="\$NCPUS"
    elif [[ -n "${PBS_NCPUS:-}" ]]; then ESM_NCPUS="$PBS_NCPUS"; ESM_NCPUS_FROM="\$PBS_NCPUS"
    else ESM_NCPUS=4; ESM_NCPUS_FROM="default"; fi
fi
ESM_COLLECTED=()

esm_init() {
    local model="$1"
    set -euo pipefail

    # Run directory: <UTC time>_<label>_<job id>, so runs sort by start time.
    local label="${ESM_RUN_LABEL:-${PBS_JOBNAME:-$model}}"
    local jobid="${PBS_JOBID:-local}"
    jobid="${jobid%%.*}"; jobid="${jobid//[\[\]]/-}"
    ESM_RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)_${label}_${jobid}"
    ESM_RUN_DIR="$ESM_RUNS_DIR/$ESM_RUN_ID"
    mkdir -p "$ESM_RUN_DIR/logs" "$ESM_RUN_DIR/outputs"
    touch "$ESM_RUN_DIR/.started"     # logs newer than this were written by this job
    ESM_STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ESM_MODEL="$model"
    export ESM_RUN_ID ESM_RUN_DIR ESM_STARTED ESM_MODEL

    exec > >(tee -a "$ESM_RUN_DIR/job.log") 2>&1
    trap _esm_finish EXIT
    echo ">> Run $ESM_RUN_ID"
    echo "   dir: $ESM_RUN_DIR"
    echo "   cpus: $ESM_NCPUS (from $ESM_NCPUS_FROM)"

    cd "$ESM_ROOT"
    _esm_gurobi_licence

    MODEL_DIR="$ESM_ROOT/models/$model"
    _esm_lock "$model"
    # shellcheck disable=SC1091
    source "$MODEL_DIR/model.sh"
    _esm_write_run_json running
    export PATH="$HOME/.local/bin:$PATH"   # where the uv installer puts uv
    model_setup
}

# One job at a time per model working copy: jobs share build/<model> (git checkout, resources/), so a
# second job would reset the code or move networks under a running one. A directory lock (atomic on
# GPFS and NFS, unlike flock) holds the owner's job id; a lock whose job is no longer known to qstat is
# stale and taken over. ESM_LOCK_WAIT=<seconds> waits for the lock instead of failing at once.
_esm_lock() {
    local model="$1" waited=0 owner
    ESM_LOCK="$ESM_ROOT/build/.lock-$model"
    mkdir -p "$ESM_ROOT/build"
    while ! mkdir "$ESM_LOCK" 2>/dev/null; do
        owner="$(cat "$ESM_LOCK/owner" 2>/dev/null || true)"
        local owner_job="${owner%% *}"
        if [[ -n "$owner_job" && "$owner_job" != local ]] && command -v qstat >/dev/null \
            && ! qstat "$owner_job" >/dev/null 2>&1; then
            echo "!! taking over a stale lock from job $owner_job (no longer queued or running)" >&2
            rm -rf "$ESM_LOCK"
            continue
        fi
        if ((waited >= ${ESM_LOCK_WAIT:-0})); then
            echo "!! build/$model is in use by another job: ${owner:-unknown owner}" >&2
            echo "   Jobs share that working copy, so they must run one after another:" >&2
            echo "   qsub -W depend=afterany:<that job id> ..., or submit with -v ESM_LOCK_WAIT=<seconds>." >&2
            ESM_LOCK=""
            exit 1
        fi
        sleep 60; waited=$((waited + 60))
    done
    echo "${PBS_JOBID:-local} $ESM_RUN_ID $(hostname) $$" > "$ESM_LOCK/owner"
}

_esm_unlock() {
    if [[ -n "${ESM_LOCK:-}" && -d "$ESM_LOCK" ]] && grep -q " $ESM_RUN_ID " "$ESM_LOCK/owner" 2>/dev/null; then
        rm -rf "$ESM_LOCK"
    fi
}

# Gurobi Web License Service: a per-job licence file from .env, outside the repo and the run dir.
_esm_gurobi_licence() {
    if [[ -f "$ESM_ROOT/.env" ]]; then
        set -a; source "$ESM_ROOT/.env"; set +a
    fi
    if [[ -z "${WLSACCESSID:-}" || -z "${WLSSECRET:-}" || -z "${LICENSEID:-}" ]]; then
        echo "!! WLSACCESSID, WLSSECRET or LICENSEID is not set (see .env.example)" >&2
        exit 1
    fi
    local dir="${TMPDIR:-$HOME}"
    (umask 077; printf 'WLSACCESSID=%s\nWLSSECRET=%s\nLICENSEID=%s\n' \
        "$WLSACCESSID" "$WLSSECRET" "$LICENSEID" > "$dir/gurobi.lic")
    export GRB_LICENSE_FILE="$dir/gurobi.lic"
}

# Copy one scenario's model-native outputs (model's outputs.txt) to outputs/<name>/ (default: the scenario).
esm_collect_outputs() {
    local scenario="$1" name="${2:-$1}"
    local dest="$ESM_RUN_DIR/outputs/$name" files=()
    mkdir -p "$dest"
    # outputs.txt -> one path or glob per line (comments and blanks dropped) -> existing files
    mapfile -t files < <(
        cd "$MODEL_WORKDIR" &&
        sed -e 's/#.*//' -e 's/[[:space:]]//g' -e '/^$/d' -e "s/{scenario}/$scenario/g" "$MODEL_OUTPUTS" |
        while IFS= read -r pattern; do compgen -G "$pattern" || true; done | sort -u
    )
    if ((${#files[@]})); then
        (cd "$MODEL_WORKDIR" && cp --parents -p -t "$dest/" -- "${files[@]}")
    fi
    echo ">> Collected ${#files[@]} output files of $scenario -> outputs/$name/"
    ESM_COLLECTED+=("$name")
    if declare -F model_after_collect >/dev/null; then
        model_after_collect "$scenario" "$dest"
    fi
}

# Copy the model-native logs this job wrote (newer than .started) into logs/.
_esm_collect_logs() {
    local pair src dest
    for pair in "${MODEL_LOG_DIRS[@]:-}"; do
        [[ -n "$pair" ]] || continue
        src="$MODEL_WORKDIR/${pair%%:*}"; dest="$ESM_RUN_DIR/${pair#*:}"
        [[ -d "$src" ]] || continue
        mkdir -p "$dest"
        (cd "$src" && find . -type f -newer "$ESM_RUN_DIR/.started" -exec cp --parents -p {} "$dest/" \;)
    done
}

_esm_write_run_json() {
    local status="$1" exit_code="${2:-}"
    local provenance=""
    if declare -F model_provenance >/dev/null; then
        provenance="$(model_provenance 2>/dev/null || true)"
    fi
    ESM_STATUS="$status" ESM_EXIT="$exit_code" ESM_PROVENANCE="$provenance" \
    ESM_SCENARIOS="${ESM_COLLECTED[*]:-}" ESM_COMMIT="$(git -C "$ESM_ROOT" rev-parse HEAD 2>/dev/null || true)" \
    ESM_DIRTY="$(git -C "$ESM_ROOT" status --porcelain --untracked-files=no 2>/dev/null | wc -l)" \
    python3 - "$ESM_RUN_DIR/run.json" <<'PY' || echo "!! could not write run.json" >&2
import json, os, socket, sys
from datetime import datetime, timezone
env = os.environ
model = {}
for line in env.get("ESM_PROVENANCE", "").splitlines():
    key, _, value = line.partition("=")
    if key == "patch":
        model.setdefault("patches", []).append(value)
    elif key:
        model[key] = value
run = {
    "run_id": env["ESM_RUN_ID"],
    "status": env["ESM_STATUS"],
    "exit_code": int(env["ESM_EXIT"]) if env.get("ESM_EXIT") else None,
    "started": env["ESM_STARTED"],
    "finished": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if env["ESM_STATUS"] != "running" else None,
    "host": socket.gethostname(),
    "job": {k: env.get(k) for k in ("PBS_JOBID", "PBS_JOBNAME", "PBS_QUEUE", "NCPUS", "PBS_O_WORKDIR")},
    "esm_gb": {"commit": env.get("ESM_COMMIT"), "uncommitted_changes": int(env.get("ESM_DIRTY") or 0)},
    "model": {"name": env["ESM_MODEL"], **model},
    "scenarios_collected": env.get("ESM_SCENARIOS", "").split(),
}
with open(sys.argv[1], "w") as f:
    json.dump(run, f, indent=2)
PY
}

_esm_finish() {
    local code=$?
    set +e
    [[ -n "${MODEL_WORKDIR:-}" ]] && _esm_collect_logs
    local status=ok; ((code == 0)) || status=failed
    _esm_write_run_json "$status" "$code"
    if [[ ! -f "$ESM_RUNS_DIR/index.tsv" ]]; then
        printf 'run_id\tstatus\texit_code\tmodel\tscenarios\n' > "$ESM_RUNS_DIR/index.tsv"
    fi
    printf '%s\t%s\t%s\t%s\t%s\n' "$ESM_RUN_ID" "$status" "$code" "$ESM_MODEL" "${ESM_COLLECTED[*]:-}" \
        >> "$ESM_RUNS_DIR/index.tsv"
    _esm_unlock
    echo ">> Run $ESM_RUN_ID finished: $status (exit $code)"
    exit "$code"
}
