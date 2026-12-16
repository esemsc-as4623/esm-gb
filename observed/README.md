# Observed data

What actually happened on the GB system, used to validate any model run through esm-gb.
This folder knows nothing about any model: models are compared to observations only through
the common results format.

| Path | What | In git |
|---|---|---|
| `observed/catalog.yaml` | Every source we use or plan to use: provider, URL, variables, resolution, coverage, licence, status, which validation metric it serves | yes |
| `observed/README.md` | These conventions | yes |
| `data/observed/<source>/<version>/` | The files themselves, as downloaded | no (`data/` is gitignored) |

`data/` can live elsewhere (e.g. HPC project storage): set `ESM_DATA_DIR`, default `<repo>/data`.

## Conventions

- **One folder per source and version.** `<source>` is the `id` in `catalog.yaml`. `<version>` is
  the retrieval date (`2027-01-15`), or the publisher's edition (`dukes-2024`) when it has one.
  A new download is a new version: never overwrite or edit raw files.
- **A `SOURCE.yaml` beside the files** records where they came from:
  ```yaml
  source: elexon_fuelhh          # catalog id
  url: https://...               # exact URL or API query used
  retrieved: 2027-01-15T10:00Z
  licence: ...
  files: {fuelhh_2020.csv: <sha256>}
  notes: ...
  ```
- **Raw stays raw.** Cleaning (time zones, settlement periods to UTC timestamps, unit conversion,
  fuel-type mapping) happens in loaders, in code, so it is reviewable and repeatable.
- **Loaders return the common results format** (being integrated from its own repo), so the
  validation metrics compare observed and modelled tables of the same shape. Until then, keep
  loader output tidy: UTC timestamps, MW for power, MWh for energy, £ for money, and the source's
  own names mapped to one carrier list.
- Data that needs a licence (marked `access: licence` in the catalog) is never copied outside
  the storage its licence allows.
