# esm-gb
Validation and enhancement of energy system models of Great Britain, starting with PyPSA-GB.

This repo does **not** contain any model's code. Each model is pinned upstream and changed only
through patches; the workflows, observed data and results around it are ours, and are written so
that another GB model can be run through the same validation.

| Path | What it is |
|---|---|
| `models/<model>/` | Everything specific to one model (today: `pypsa-gb`), see below |
| `workflows/` | HPC job scripts; `common.sh` is the model-agnostic job setup they share |
| `observed/` | Catalog and conventions for observed GB system data (files go in gitignored `data/`) |
| `resources/analysis/` | Small run summaries we keep (`*_summary.json`) |
| `runs/` | One folder per job: logs, provenance, model-native outputs (gitignored) |
| `build/` | Model working copies, rebuilt by setup (gitignored) |

### `models/pypsa-gb/`

| Path | What it is |
|---|---|
| `UPSTREAM` | The upstream repo URL and the exact commit we run (tag `v2.3.0`, `4f10159`, 2026-11-23) |
| `patches/` | Every change we make to upstream files, one patch per change, each with a message saying *why*. **This is the change log.** |
| `overlay/` | Files that are wholly ours but that upstream must find in its own tree, linked in at the same relative path. Today: our scenarios, `overlay/config/studies/esm-gb.yaml` |
| `pyproject.toml`, `uv.lock`, `.python-version` | The Python environment (uv), pinned to the versions upstream tested |
| `setup.sh` | Clones upstream into `build/PyPSA-GB`, pins it, applies `patches/`, links `overlay/`, installs `.venv` |
| `export-patches.sh` | Saves changes you committed in `build/PyPSA-GB` back into `patches/` |
| `model.sh` | The model's side of the contract with `workflows/common.sh`: where it runs, its log folders, its setup and provenance |
| `outputs.txt` | The model-native outputs of one scenario, collected into each run |

Where things go:
- **Patch**: any change to an upstream file.
- **Overlay**: a new file upstream has to find inside its own folder (e.g. a scenario study). It may not replace an upstream file; `setup.sh` refuses.
- **`workflows/`**: anything that drives the model from outside (job scripts, sweeps, plotting, notebooks).

## Running on the HPC

Nothing runs locally; every job is submitted to the HPC.

```bash
cp .env.example .env                              # then fill in the Gurobi WLS credentials
curl -LsSf https://astral.sh/uv/install.sh | sh    # once, on a login node
models/pypsa-gb/setup.sh                          # once, on a login node (needs internet)

qsub workflows/baseline.pbs                       # submit from the repo root
qsub workflows/runtime.pbs                        # solver-scaling sweep
qsub workflows/pypsa_ab.pbs                       # PyPSA 1.0.7 vs 1.2.4 on the same scenario (see "PyPSA version")
# qstat -u $USER
```

Each job re-runs `setup.sh` first, so it always runs exactly the committed patches and overlay.
Jobs install the Python environment **offline**, from the uv cache that `setup.sh` fills on the login node, so
compute nodes never need internet (`qsub -v UV_OFFLINE=0 ...` to allow downloads). Run `setup.sh` on a login
node again whenever `uv.lock` changes. On a slow network `setup.sh` retries (300 s timeout, 3 attempts; set
`UV_HTTP_TIMEOUT` to change), and copies files rather than hardlinking them from the cache, which fails across GPFS filesystems.
Downloaded data and weather cutouts in `build/PyPSA-GB` are kept between runs.

### Runs: where logs and outputs go

Every job writes one folder, `runs/<UTC start>_<job name>_<job id>/` (`ESM_RUNS_DIR` moves `runs/`):

```
runs/20270115T093000Z_pypsa_gb_baseline_123456/
  run.json             provenance: job, host, esm-gb commit, upstream pin + patches applied, uv.lock hash, timing, exit code
  job.log              everything the job printed (also when it fails)
  logs/
    rules/             Snakemake rule logs written by this job, incl. solve_network_<scenario>.solver.log (raw solver log)
    benchmarks/        Snakemake benchmark tables (time, memory per rule)
    snakemake/         Snakemake's own log of each invocation
  outputs/<scenario>/  model-native outputs (solved network .nc, result CSVs, market outputs, dashboards), per outputs.txt
  runtime/             runtime.pbs only: runtime_runs.csv, per-thread benchmarks and solver logs
runs/index.tsv         one line per finished job: run_id, status, exit code, model, scenarios
```

Logs are collected from the model's working copy when the job exits, keeping only files the job wrote.
PBS still writes its own `<job name>.o<id>` file in the submit folder (gitignored); `job.log` holds the same output.
Each scenario's `*_summary.json` is also copied to `resources/analysis/` for committing.
The common results format (from its own repo, to be integrated) will be built from `outputs/<scenario>/`.

### Our scenarios

Our scenarios live in `models/pypsa-gb/overlay/config/studies/esm-gb.yaml`, not in patches to upstream's
`scenarios.yaml`. Jobs load them with `PYPSA_GB_STUDIES=esm-gb` (set in `model.sh`). A study may only **add**
scenarios: to vary an upstream one, give it a new ID there. This is upstream's own studies mechanism
(`config/studies/README.md`): templates are composed with `inherits:`, every new ID writes `targets` and `method`,
and keys are nested by domain (`network.clustering`, `thermal.availability_factors`, ...).

| Scenario | What |
|---|---|
| `Baseline_2020_clustered` | ETYS clustered to GSP zones, 7-13 Dec 2020, upstream defaults; replaces upstream's broken `Historical_2020_clustered` |
| `Runtime_2020_{zonal,reduced,ETYS,clustered}_{1w,1m,1y}` | Solver-scaling study, with the shared dispatch calibration (`templates.calibration`) |

The baseline also runs upstream's own `Historical_2020_zonal` and `Historical_2020_reduced` (1-7 Jan 2020) and
`Historical_2020_ETYS` (7-13 Dec 2020), unchanged.

## Changes to upstream

The patches are the source of truth; this list is a summary.

| Patch | Change | Why | Upstream status |
|---|---|---|---|
| 0001 | Catch pyproj failures in `add_to_network.py` | pyproj's compiled libraries can fail on the HPC and kill the run | Not upstream |
| 0002 | Re-encode two plant names in `nominatim_cache_failures.txt` as UTF-8 | `UnicodeDecodeError` on Linux | Fixed upstream in f97dd70; drop when moving past it |
| 0003 | Add 2020 to `cutouts_config.yaml` | Every baseline scenario uses 2020 weather | Local setting |
| 0004 | `--config solver_threads=N` overrides solver threads | Thread sweep in `workflows/runtime.pbs` | Not upstream |
| 0005 | Solver log to `logs/solve_network_<scenario>.solver.log` | Keep raw solver logs per scenario | Not upstream |
| 0006 | Thermal efficiencies per carrier on the historical path (`marginal_costs.thermal_efficiency`, optional per-unit file) | Every historical thermal unit kept the 0.5 placeholder: all gas units had one cost and OCGT ran like CCGT | Not upstream (v2.3.0 fixed the carbon factors, not this) |

Upstream issues we work around rather than patch:
- `Historical_20{19,20}_clustered` nest their clustering keys under `config:`, where `rules/network_clustering.smk` does not read them, so they fail. Still so in v2.3.0. Our clustered scenarios set the keys at the top level. Worth reporting upstream.

Not patched, on purpose:
- `config/config.yaml` `run_scenarios`: every command passes `--config scenario=...`, which takes precedence over that list.
- `envs/*.yaml`: replaced by `pyproject.toml` + `uv.lock`. Conda-only binaries (glpk, proj, pandoc, graphviz, libgdal-netcdf) are not needed with the PyPI wheels.

## Making a change to upstream code

```bash
models/pypsa-gb/setup.sh
cd build/PyPSA-GB            # on branch 'patched'
# edit files, then commit with a message that says why:
git commit -am "Short summary" -m "Why this was needed..."
cd ../..
models/pypsa-gb/export-patches.sh   # writes models/pypsa-gb/patches/NNNN-*.patch
git add models/pypsa-gb/patches && git commit -m "Add patch: ..."
```

To change an existing patch, rewrite that commit in `build/PyPSA-GB` (`git commit --amend` for the latest, `git rebase -i` for an older one), then run `export-patches.sh`.
`setup.sh` refuses to run while `build/PyPSA-GB` has commits or edits not yet saved in `patches/` (`FORCE=1` discards them).

## Moving to a newer upstream

1. Set `UPSTREAM_REF` in `models/pypsa-gb/UPSTREAM` to the new commit or tag.
2. Copy the version pins from that commit's `envs/pypsa-gb-stable.yaml` into `[tool.uv] constraint-dependencies` in `models/pypsa-gb/pyproject.toml`, then run `uv lock --project models/pypsa-gb`.
3. Run `models/pypsa-gb/setup.sh`. If a patch no longer applies, `git am` stops on it: fix the conflict in `build/PyPSA-GB`, `git add` the files, `git am --continue`, then run `export-patches.sh`. Drop patches upstream has made unnecessary (`git am --skip`).
4. Check `overlay/config/studies/esm-gb.yaml` against the new scenario schema.

Moved to v2.3.0 on 2026-12-18 (from `8e084af`). What changed for us:
- Patches: 0001, 0002 applied as they were (f97dd70 is still not in v2.3.0, so 0002 stays). The old 0005 (study files) is
  built in and was dropped. The cutout year, threads and solver-log patches were rewritten for the restructured files.
  The cost-formula patch shrank to thermal efficiencies only: v2.3.0 fixed the carbon factors itself
  (gas 183 kg/MWh_th gross CV, oil 267, waste 180). 2020 formula MC now: CCGT 40.5, OCGT 56.8, coal 57.4 GBP/MWh.
- Environment: linopy 0.9.1, gurobipy 13.0.3, snakemake held <9.14 (upstream's reasons are in
  `models/pypsa-gb/pyproject.toml`). gurobipy 13 needs a WLS licence valid for Gurobi 13. PyPSA: see below.
- Defaults: solver threads default to 2 (was 4); the job scripts pass `solver_threads`. Interconnector flows stay fixed
  to observed on historical years (`interconnectors.historical_flow_mode: fixed`).
- The study file was rewritten (`inherits`, `targets`/`method`, `network.clustering: gsp_spatial`), and the
  leakage rules (`observed_inputs.yaml`) moved to the new key paths. `declare_inputs.py` now fails on a config path
  that does not exist, so a later rename cannot switch a rule off silently.
- Checked on 2026-12-18: every esm-gb scenario resolves with upstream's loader, and `snakemake -n` builds the DAG for
  zonal, clustered and ETYS scenarios. Not yet run on the HPC.

## PyPSA version

We run **PyPSA 1.2.4**, not upstream's 1.0.7 (`<1.1`), because the translator project imports our solved networks
and handoffs with 1.2.4 (and the 2026-12 HPC runs, from the old unpinned conda environment, already used it).
Reviewed on 2026-12-18:
- The environment resolves with only pypsa changing.
- Upstream's 35 optimisation test files: all pass on 1.0.7; on 1.2.4, 4 tests in
  `tests/unit/test_wholesale_commitment.py` fail (the market's unit-commitment path: infeasible windows, status frame
  read as zero). Likely PyPSA 1.1.0 applying start-up/shut-down ramp limits at the first snapshot, and the empty
  `generators_t.status` frame set before the solve. **Patch this before any market or unit-commitment scenario**
  (Validation_*, the MILP rung). Upstream also measured market LPs building 2-3x slower on 1.2.
- Release notes 1.0.7-1.2.4: result-changing fixes (load sign, static `p_set`, storage `p_set` as net) touch
  features PyPSA-GB uses only in future-year demand and the market, not our historical LP dispatch.
- PyPSA 1.2 reads environment variables starting `PYPSA_` as options, so every import warns
  `Unknown option 'gb_studies' from env var 'PYPSA_GB_STUDIES'`. Harmless; the name is upstream's.

Networks pass between rules as pickles, which only load under the PyPSA version that wrote them. `model.sh`
(`pypsa_gb_check_resources`) records the version in `build/PyPSA-GB/resources/.pypsa_version` and, when it changes,
moves `resources/network` and `resources/market` to `resources/stale/pypsa-<old>_<time>/` so they are rebuilt.
Delete stale folders by hand.

`workflows/pypsa_ab.pbs` builds and solves the same scenario under both versions (reference environment from the
lock at esm-gb `3c45549`, in `build/pypsa-ref/`) and compares them with `esm-compare`. Prepare it once on a login node:
`PREPARE_ONLY=1 bash workflows/pypsa_ab.pbs`.

## Adding another model

Add `models/<name>/` with a `model.sh` (contract described at its top, see `models/pypsa-gb/model.sh`), an
`outputs.txt`, and whatever pins and patches it needs; job scripts then call `esm_init <name>`. Validation
works on the common results format and `observed/`, so it does not change.
