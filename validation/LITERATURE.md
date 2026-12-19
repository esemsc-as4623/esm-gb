# How do others know their setup is good enough?

This is a summary of two literature surveys done on 2026-12-17. Verification marks:
- **[V]**: we read the primary text or the abstract.
- **[S]**: confirmed from snippets or secondary citations only.

Numbers marked [S] need checking before we quote them.

## PyPSA-Eur's trust argument

PyPSA-Eur is trusted for capacity expansion even though it is coarse. That trust does **not** come from
backcasting skill. It rests on six kinds of evidence:

1. **Input layers checked against official statistics.**
   - Hörsch et al. 2018, *Energy Strategy Rev.* 22:207, doi:10.1016/j.esr.2018.08.012 [V].
   - Circuit-km per voltage level is within a mean absolute error (MAE) of 7–15% of ENTSO-E.
   - Plant capacity per country is within a 12% MAE of ENTSO-E SO&AF.
   - Renewable potentials fall within literature ranges.
   - A peak-hour optimal power flow shows that clustering absorbs bus-assignment errors: 20 GW of load
     shed at full resolution, about none at 362 buses.
2. **Feasibility after disaggregation ("inverse methods").**
   - Frysztacki, Hagenmeyer & Brown 2023, *Energy* 281, arXiv:2209.02364 [S].
   - Coarse expansion results are pushed down to the high-resolution network and dispatched there.
   - Models of Europe with 100–200 nodes lead to more than 3–7% load shedding. One node per country is
     "insufficient".
3. **Resolution convergence, with the source of each error separated.**
   - Frysztacki et al. 2021, *Appl. Energy* 291:116726 [V abstract].
   - Finer *resource* resolution cuts cost by up to 10%. Finer *network* resolution raises it by up to
     23%. The two errors have opposite signs and partly cancel.
   - Neumann et al. 2022 [V abstract]: ignoring losses overstates grid expansion by 20%.
   - Clustering methods (Frysztacki et al. 2022, *Energy Informatics* 5:4 [S]): hierarchical clustering
     beats k-means, which beats clustering by country.
4. **Robustness rather than one optimum.**
   - Many weather years: Gøtske et al. 2024, *Nat. Commun.*, 62 years, ±10% in cost [S].
   - Near-optimal (MGA) spaces: Neumann & Brown 2021 [S].
   - Cost sensitivity: Schlachtberger et al. 2018 [S].
5. **Openness and candid lists of limitations.**
   - The docs "Validation" page [V] has a qualitative 2019 backcast that publishes no numbers. Known
     errors: wind and solar overestimated, coal and lignite switching, no nuclear outages, missing NTCs.
   - GitHub issue #462 [V], a living validation register, was re-opened because "not completed".
6. **Hourly skill metrics, which came only recently and from third parties.**
   - Karkossa, Saretta, Gullach & Victoria 2026, arXiv:2606.16486 [V].
   - PyPSA-Eur at 39 nodes, hourly, 2020–2024, with a 2-week rolling horizon and the historical fleet.
   - **The time series of fuel and CO2 prices dominates price skill.** Hourly SMAPE fell from 53.5% with
     static fuel prices to 21.3% with daily or weekly ones, and in 2022 from 96.7% to 22.6%.
   - Remaining biases: too little gas and too much coal, wind and solar overestimated.

**What PyPSA-Eur does not do:** claim predictive accuracy for expansion, calibrate to reproduce
history, model unit commitment, outages or market power in the core model, or publish error metrics in
its official validation.

**What this means for us.** Our dispatch backcast is already a stronger test than PyPSA-Eur publishes.
For the capacity-expansion step we should borrow practices 2, 3 and 4, which are tests on model
outputs that need no observations.

## open-TYNDP: how a PyPSA-Eur expansion setup is benchmarked

open-TYNDP (Open Energy Transition) reproduced ENTSO-E's TYNDP 2024 (NT, 2030 and 2040, CY2009) with
PyPSA-Eur, and now tracks TYNDP 2026 [V: open-tyndp.openenergytransition.org results, methodology, FAQ; repo
`config/benchmarking.default.yaml`, `scripts/sb/make_benchmark.py`, `scripts/cba/make_cba_benchmark.py`].
- It reproduces first, then extends: the 2024 replication is frozen on branch `tyndp-2024` (v0.9.2).
- The primary reference is TYNDP's hourly Market Model output files; the Scenarios Report comes second.
- It harmonises exogenous inputs only (PEMMDB, PECD, NTCs, nodes). Where public inputs and the reference's
  fixed values disagree, it takes the reference's.
- Metric suite (Wen et al. 2022, Table 1): sMPE, sMAPE, sMdAPE, RMSLE, growth error, missing pairs, per
  table × carrier × bus/country. A pooled total row; no composite score; no pass or fail thresholds.
- The cost-benefit analysis is checked against TYNDP's B1–B4 indicators (an average of 5 models, outliers
  removed): sMAPE and sMdAPE over 126 projects.
- Deviations are documented and traced to modelling choices. Benchmarks are published on Zenodo with every
  release (doi:10.5281/zenodo.18608105 for the 2024 cycle). CI runs reduced solves plus the benchmark.
- How we use it: `validation/PLAN.md` §2c; metrics in `esm.validation.metrics.benchmark_metrics`.

## What "good" looks like in published backcasts

| Metric (hourly wholesale price) | Normal years | Crisis (2022) | Source |
|---|---|---|---|
| MAE | 3–8 €/MWh (10–15% of mean) | 25–75 €/MWh | Beran et al. 2019 *Util. Policy* 58:27 [V]; Abuzayed 2025 EPRG WP2521 [V] |
| Pearson r | 0.85–0.96 | about 0.65 | Abuzayed 2025 [V] |
| R² | 0.6–0.8 | about 0.2 | Beran; Abuzayed [V] |
| Model/observed standard deviation | 0.8–0.9 (models are too smooth) | — | Beran; Abuzayed; Ward, Green & Staffell 2019 [S] |
| Daily SMAPE | about 20% (PyPSA-Eur, EU) | about 23% | Karkossa 2026 [V] |
| Negative-price hours | badly under-predicted (11 vs 324) | — | Beran [V] |

| Annual generation by fuel | Typical error | Source |
|---|---|---|
| Nuclear, coal, lignite | ±2–7% | Beran [V] |
| Gas, the marginal and flexible fuel | under-dispatch of up to −20% is common | Beran; Karkossa [V] |
| Biomass, hydro, storage | ±7–15% | Beran [V] |
| Accuracy suite for annual energy | sMPE, sMAPE, sMdAPE, RMSLE, growth error | Wen, Jaxa-Rozen & Trutnevyte 2022, *Appl. Energy* 325 [V] |
| Noise floor of GB demand "truth" | about 4% | Wilson et al. 2021 ESPENI [S] |

Where we stand: our **2020 zonal run under upstream defaults** has a price r of 0.28 and a standard
deviation ratio of 0.24. That is far below every published fuel-price-driven backcast, and is
consistent with the cost-formula bugs (lifecycle carbon factors, fixed upstream in v2.3.0, and the 0.5
placeholder efficiency, fixed by our patch 0006).

## Practices adopted, and where they live

| Practice | Source | In esm-gb |
|---|---|---|
| Leakage taxonomy: no test set, preprocessing on all data, illegitimate features, temporal leakage, non-independence | Kapoor & Narayanan 2023, *Patterns* 4:100804 [V] | Declarations plus `esm-score` status (`src/esm/validation/leakage.py`); buffer between train and test windows (`validation/periods.yaml`) |
| Skill relative to a naive benchmark (rMAE vs seasonal naive); at least one test year; Diebold–Mariano tests | Lago et al. 2021, *Appl. Energy* 293:116983 [V] | `metrics.skill`, seasonal-naive baseline; DM test still **to add** |
| Pre-registered thresholds and splits | Kapoor & Narayanan; NERA SEM backcast 2025 as the counter-example (in-sample uplift) [V] | `validation/periods.yaml` splits; thresholds still **to freeze** in PLAN.md |
| Report crisis and normal periods separately | Abuzayed 2025; Karkossa 2026 [V] | Per-window scorecards, with windows labelled by category |
| Time-varying fuel and carbon prices as the main forcing | Karkossa 2026 [V] | **To do**: daily NBP / UK ETS / CPS provider; replaces same-year MID calibration |
| Calibrate wind and solar against metered output, not blanket factors | PyPSA-Eur offshore factor 0.8855 [V]; Staffell & Pfenninger 2016 [S] | **To do**: bias-correction provider fitted on training windows (B1610 + BOALF) |
| Living validation register | PyPSA-Eur issue #462 [V] | `validation/PLAN.md` |
| Disaggregate coarse expansion results and re-dispatch at full resolution | Frysztacki 2023 [S]; NREL ReEDS → PLEXOS [S] | Capacity-expansion phase |
| Many weather years; benchmark time aggregation against hourly; chronology for storage | Pfenninger 2017 [S]; Kotzur 2018 [S]; Hilbers 2019 (UK) [S] | Capacity-expansion phase (LDES) |

## Not verified

- Numbers in Unnewehr et al. 2022 (PyPSA-Eur network-resolution validation).
- The paywalled results of Ward, Green & Staffell 2019, EuroMod (Mendes et al. 2024), Poncelet 2016 and
  Pfenninger 2017.
- Validation numbers for Dispa-SET, ELMOD, DIETER, EMMA and highRES.
- Any GB statement from NESO, Aurora or AFRY on PLEXOS or BID3 validation.
- A quantified justification for PyPSA-Eur's 3-hourly default.
