# Publishing results: the release standard

Every result we share (a validation round, a benchmark, a study) is published as a release bundle, as
open-TYNDP does with each release on Zenodo, plus the parts it leaves out. `esm-release` builds the bundle
from finished runs: `runs/<run_id>/`, written by `workflows/common.sh`.

## What open-TYNDP publishes (Zenodo, v0.10, TYNDP 2026 cycle)

| Folder | Content |
|---|---|
| `csvs/` | summary tables over all planning years: capacities, energy, balances, prices, costs, market values, capacity factors, nodal versions |
| `benchmarks/<cycle>/` | KPI tables by bus and by country (sMPE, sMAPE, sMdAPE, RMSLE, growth error, missing counts, reference, version), per-indicator CSVs and plots; `resources/` holds the reference tables and the model's tables in the same tidy format (bus, carrier, value, table, unit, year, scenario, source); `performances/` holds runtime and memory per rule |
| `graphs/`, `maps/` | balance plots, time series, heatmaps, static and interactive maps |
| `logs/` | rule and solver logs |

Its strengths are that the comparison is reproducible from the files alone (the reference and model
tables are both included, in one format), it is versioned with the code, and runtime is published.

## Our bundle (`esm-release`)

Everything above, plus:

| Addition | Why |
|---|---|
| `config/<scenario>.yaml`: the exact merged configuration | a result can be re-run and audited without reconstructing the config layers |
| `validation/<scenario>/observed_inputs.json`: leakage declarations | a reader can see which observed data was fed in and which comparisons are skill |
| `inputs/`: esm-gb and model `uv.lock`, upstream pin, patches, overlay, observed-input rules, carrier mapping, data catalog | the code and environment are pinned exactly |
| `inputs/data/`: checksums and sources of every external dataset as downloaded | proves which data edition was used without redistributing data we may not have rights to |
| `thresholds.yaml` (committed before results were seen) and pass/fail per metric | agreement is judged against stated criteria, not described after the fact |
| `deviations.yaml`: the deviation register | every difference from the reference is explained or flagged |
| `manifest.json`, `SHA256SUMS`, `CITATION.cff`, `.zenodo.json` | provenance, integrity, citation and upload metadata |

## Rules

1. **One commit.** A release comes from runs of a single esm-gb commit with no uncommitted changes, all
   successful. `esm-release` refuses anything else unless told; the manifest then records the exception.
2. **Immutable.** A release name is used once. Corrections are a new version that says what changed.
3. **References beside results.** Benchmark tables include the reference values in the same tidy format
   (bus, carrier, value, table, unit, year, scenario, source), so anyone can recompute the metrics.
4. **Metrics as open-TYNDP computes them** (Wen et al. 2022; `esm.validation.metrics.benchmark_metrics`),
   so numbers can be compared across projects; plus our thresholds and leakage status.
5. **Licences.** Results CC-BY-4.0 by default. Model code keeps its own licence (PyPSA-GB: MIT). Input
   data is not redistributed unless its licence allows it; its checksums and source URLs always are.
6. **Size.** Solved networks are opt-in (`--with-networks`); figures and maps go in when they are part of
   the argument.
7. **Where.** Zenodo (DOI per version, concept DOI for the series), linked from the esm-gb repository
   and tagged there (`git tag <release name>` on the release commit).

## Steps

    esm-release runs/<id> [runs/<id> ...] --name v0.1-cp30-stage1 --title "..." --author "Family, Given" --tar
    # review runs/releases/<name>/README.md, then upload the .tar.gz (or the folder) to Zenodo
    git tag v0.1-cp30-stage1 <commit in manifest.json> && git push --tags

Before the first public release, decide: the esm-gb licence (there is no LICENSE file yet), the author
list, and whether the repository itself becomes public.
