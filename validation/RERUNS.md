# Reruns owed: clean-up and harmonisation log

Corrections land one at a time; the runs behind the final figures must all share one model state. This log
records, for each correction, which existing runs it makes stale. When progress allows, schedule the
harmonisation set (bottom) from one pushed commit, so every final figure comes from the same code and data.

Rule: add a row whenever a fix changes model inputs, model code or scoring. Mark it done when the
harmonisation set has been re-run past it.

## Corrections and what they invalidate

| # | Date | Correction | Where | Makes stale | Status |
|---|---|---|---|---|---|
| 1 | 2026-12-23 | Wind signal for stress periods from BM-metered FUELHH, not AGWS | ed93baf, src/esm/periods/signals.py | esm-periods windows and splits.yaml (stress window choice); no model run | owed: re-run esm-periods |
| 2 | 2026-12-26 | MEL caps extended to 2021 | e0843b8 | nothing: the 2019-2020 rows are unchanged (only 2021 added) | none |
| 3 | 2026-12-26 | Zonal links file per scenario (patch 0012) | 0012 | network runs before it (N0 placeholder topology) | done for 2020/2021 network runs |
| 4 | 2026-12-27 | Tummel hydro placed at Tummel Bridge, not beside Glenlee (DUKES 5.11 coordinates) | patch 0013 (uncommitted) | every run: Tummel (34 MW) moves zone. Small, but final figures must carry it | owed |
| 5 | 2026-12-27 | SSE hydro cascade BMUs (CAS-*) mapped to their model stations | src/esm/viz/egu_figures.py BM_OVERRIDES (uncommitted) | analysis only: fig 2 caches rebuilt; matched hydro 2.5 vs 3.6 TWh became 5.4 vs 5.5 (2019+2020) | done (figures rebuilt) |
| 6 | 2026-12-27 | Embedded wind overlap exclusion: dispatch_study has it OFF, network_study ON | esm-gb.yaml | dispatch runs (Stages A-D, dt sweep) are not on the same wind accounting as the network runs | owed: decided by the wind fix (#8) |
| 7 | pending | Formulation choice: D1 (LP) vs D2 (linearised UC) | esm-gb.yaml | network runs, dt sweep, expansion base | owed |
| 8 | pending | Wind fix: performance factors and embedded accounting | esm-gb.yaml, maybe a patch | every run | owed |
| 9 | 2026-12-20 | Provenance: the HPC run of 26 Dec records commit 50ce0a8, not in our history | workflows | all runs from unpushed commits | owed: harmonisation runs from a pushed, tagged commit |
| 10 | 2027-01-02 | Expansion builds: CP30 storage failed on Zonal (site-code pin looked for ETYS substation codes, run 802960); patch 0017 skips the pin where the network names no codes | patch 0017 | CP30 2030 builds (none landed); FES 2035 builds of 802960 unaffected (no site-code rows) | owed: CP30 builds rerun |

## The harmonisation set (run once #4, #7 and #8 are settled)

All from one tag (e.g. `harmonise-1`), at the final configuration unless stated, years 2019, 2020, 2021
(and 2022-2025 once their observed data, MEL caps and cutouts are in):

1. Formulation and forcing ladder (fig 3): A0, A1, B1, E1/E2, D0, D1, D2, plus the wind rungs, copperplate, 1 h.
2. Time-step sweep (figs 2, 2b, 2c): final configuration at 1, 2, 3, 4, 6, 12, 24 h.
3. Network rungs: N0, N1, N2q, N2h for 2020; N1, N2q for 2021 onwards (NESO limits start 2019-10: no N2 for 2019).
4. Stress windows: esm-periods re-run, then window scoring on the harmonised runs.
5. Capacity expansion arms (vanilla, calibrated, single-correction rungs) once the expansion setup exists.
6. Every validation lens computed for every run (lens applicability matrix in validation/PLAN.md).
