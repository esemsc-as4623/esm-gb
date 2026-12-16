# PyPSA-GB
A full exploration of the package including validation, and enhancement.

This repo does **not** contain PyPSA-GB itself. It holds:

| Path | What it is |
|---|---|
| `UPSTREAM` | The upstream repo URL and the exact commit we run (`8e084af`, 2026-06-30) |
| `patches/` | Every change we make to upstream files, one patch per change, each with a message saying *why*. **This is the change log.** |
| `pyproject.toml`, `uv.lock` | The Python environment (uv), pinned to the versions upstream tested |
| `setup.sh` | Clones upstream into `build/PyPSA-GB`, pins it, applies `patches/`, installs the environment |
| `export-patches.sh` | Saves changes you committed in `build/PyPSA-GB` back into `patches/` |
| `workflows/` | scripts to build and run PyPSA-GB, perform validation and enhancement |
| `resources/analysis/` | Baseline results we keep |

## Baseline

We start with using PyPSA-GB, off-the-shelf to understand how it works. Our goal is to run a **minimal, reproducible baseline** of the system.

### Running locally

```bash
git clone https://github.com/esemsc-as4623/esm-gb.git
cd esm-gb

# Install uv once (see https://docs.astral.sh/uv/getting-started/installation/)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Clone + pin + patch PyPSA-GB, and build .venv from uv.lock
./setup.sh
source .venv/bin/activate

# Gurobi licence: a gurobi.lic in your home directory
# (the PBS jobs write one from the WLS credentials in .env)

cd build/PyPSA-GB

# Dry run to check workflow
snakemake --config scenario=Historical_2020_zonal --cores 4 -n -p

# Generate cutouts
snakemake -s Snakefile_cutouts --cores 1

# Run the baseline scenarios explicitly
snakemake --config scenario=Historical_2020_zonal --cores 4
snakemake --config scenario=Historical_2020_reduced --cores 4
snakemake --config scenario=Historical_2020_ETYS --cores 4
snakemake --config scenario=Historical_2020_clustered --cores 4
```

### Running on HPC

```bash
cp .env.example .env        # then fill in the Gurobi WLS credentials
curl -LsSf https://astral.sh/uv/install.sh | sh   # once, on a login node
./setup.sh                  # once, on a login node (needs internet)

qsub workflows/baseline.pbs           # submit from the repo root
qsub workflows/runtime.pbs            # solver-scaling sweep
# qstat -u {YOUR-USERNAME-HERE}
```

Each job re-runs `./setup.sh` first, so it always runs exactly the committed patches.
Downloaded data and cutouts in `build/PyPSA-GB` are kept between runs.
`baseline.pbs` copies `resources/analysis/` back into this repo at the end.

## Changes to upstream

The patches are the source of truth; this list is a summary.

| Patch | Change | Why | Upstream status |
|---|---|---|---|
| 0001 | Move `Historical_20{19,20}_clustered` clustering settings out of `config:` | The clustering rule reads `boundaries_path` at the top level, so clustered runs failed | Bug in upstream; worth a PR |
| 0002 | Catch pyproj failures in `add_to_network.py` | pyproj's compiled libraries can fail on the HPC and kill the run | Not upstream |
| 0003 | Re-encode two plant names in `nominatim_cache_failures.txt` as UTF-8 | `UnicodeDecodeError` on Linux | Fixed upstream in f97dd70; drop when moving past it |
| 0004 | Add 2020 to `cutouts_config.yaml` | Every baseline scenario uses 2020 weather | Local setting |
| 0005 | Solve `Historical_2020_clustered` for one week (7-13 Dec 2020) | Test run | Local setting |
| 0006 | `--config solver_threads=N` overrides solver threads | Thread sweep in `RUNTIME.pbs` | Not upstream |
| 0007 | `Runtime_2020_*` scenarios | Solver-scaling study | Local |

Not patched, on purpose:
- `config/config.yaml` `run_scenarios`: every command passes `--config scenario=...`, which takes precedence over that list.
- `envs/*.yaml`: replaced by `pyproject.toml` + `uv.lock`. Conda-only binaries (glpk, proj, pandoc, graphviz, libgdal-netcdf) are not needed with the PyPI wheels.

## Making a new change to upstream code

```bash
./setup.sh
cd build/PyPSA-GB            # on branch 'patched'
# edit files, then commit with a message that says why:
git commit -am "Short summary" -m "Why this was needed..."
cd ../..
./export-patches.sh         # writes patches/NNNN-*.patch
git add patches && git commit -m "Add patch: ..."
```

To change an existing patch, rewrite that commit in `build/PyPSA-GB` (`git commit --amend` for the latest, `git rebase -i` for an older one), then run `./export-patches.sh`.
`setup.sh` refuses to run while `build/PyPSA-GB` has commits or edits not yet saved in `patches/` (`FORCE=1 ./setup.sh` discards them).

Your own new files (job scripts, notebooks, analysis) go in this repo, not in patches.

## Moving to a newer upstream

1. Set `UPSTREAM_REF` in `UPSTREAM` to the new commit or tag.
2. Copy the version pins from that commit's `envs/pypsa-gb-stable.yaml` into `[tool.uv] constraint-dependencies` in `pyproject.toml`, then run `uv lock`.
3. Run `./setup.sh`. If a patch no longer applies, `git am` stops on it: fix the conflict in `build/PyPSA-GB`, `git add` the files, `git am --continue`, then run `./export-patches.sh`. Drop patches upstream has made unnecessary (`git am --skip`).

Status against upstream v2.3.0 (2026-11): patches 0002-0004 apply (0003 is already upstream), and 0001, 0005, 0006 and 0007 conflict, because v2.3.0 restructured `scenarios.yaml` (settings moved under `network:`) and `solve.smk`. Upgrading means reworking those four.
