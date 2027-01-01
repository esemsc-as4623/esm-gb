# How do others know their setup is good enough?

This is a summary of two literature surveys done on 2026-12-17, updated on 2026-12-20 after reading 14 papers in full (PDFs in `validation/references/`, not tracked) and the BID3 and SEM PLEXOS backcast reports. Verification marks:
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
   - Frysztacki, Hagenmeyer & Brown 2023, *Energy* 281, arXiv:2209.02364 [V]. Curtailment differs
     1–3% between disaggregation methods; re-optimising locally gives the least (about 11% of demand).
   - Coarse expansion results are pushed down to the high-resolution network and dispatched there.
   - Models of Europe with 100–200 nodes lead to more than 3–7% load shedding. One node per country is
     "insufficient".
3. **Resolution convergence, with the source of each error separated.**
   - Frysztacki et al. 2021, *Appl. Energy* 291:116726 [V]. 37 to 1,024 nodes; grid expansion lowers
     cost by about 16%.
   - Finer *resource* resolution cuts cost by up to 10%. Finer *network* resolution raises it by up to
     23%. The two errors have opposite signs and partly cancel.
   - Neumann et al. 2022 [V]: ignoring losses overstates grid expansion by 20%.
   - Clustering methods (Frysztacki et al. 2022, *Energy Informatics* 5:4 [V]): Ward's hierarchical
     clustering on annual capacity factors over connected nodes keeps the best wind site (53.3% CF) at 97
     nodes; k-means needs 517 nodes and keeps a worse one (49.7%).
4. **Robustness rather than one optimum.**
   - Many weather years: Gøtske et al. 2024, *Nat. Commun.* 15:10680 [V]: 62 years (1960–2021), ±10% in
     cost; 2010 the most expensive design year, 2020 the least robust (90% adequacy); designs from
     compound-event years (1966, 1968) the most robust; winter wind droughts with cold drive unserved energy.
   - Near-optimal (MGA) spaces: Neumann & Brown 2021 [V]: a 0.5% cost slack already allows a large
     range of investments.
   - Cost sensitivity: Schlachtberger et al. 2018 [V]: changes under 3.5% across the weather years tested;
     four-year vs single-year cost differs by up to 5.5%.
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
| Model/observed standard deviation | 0.8–0.9 (models are too smooth) | — | Beran; Abuzayed [V] |
| GB P10–P90 price range, SRMC merit order vs observed (2009–2016) | £7.08 vs £24.65/MWh (ratio 0.29); mean £42.80 vs £42.91 | — | Ward, Green & Staffell 2019 [V] |
| Hourly price RMSE, 27-node Europe (EuroMod, 2017–2020) | 15–18 €/MWh; bid spread δ fitted in sample cuts price error 40% | — | Mendes, Green & Staffell 2024 [V] |
| BID3 GB backcast (2015), in sample, flows fixed | mean price within 0.5%; hourly mean abs. difference 15%; constraint cost +6% | — | Pöyry & National Grid 2017 [V] |
| SEM PLEXOS backcasts (Ireland), in sample, with uplift | multi-year mean price within 0.1–3% | — | NERA 2021, 2025 [V] |
| Daily SMAPE | about 20% (PyPSA-Eur, EU) | about 23% | Karkossa 2026 [V] |
| Negative-price hours | badly under-predicted (11 vs 324) | — | Beran [V] |

| Annual generation by fuel | Typical error | Source |
|---|---|---|
| Nuclear, coal, lignite | ±2–7% | Beran [V] |
| Gas, the marginal and flexible fuel | under-dispatch of up to −20% is common | Beran; Karkossa [V] |
| Biomass, hydro, storage | ±7–15% | Beran [V] |
| Accuracy suite for annual energy | sMPE, sMAPE, sMdAPE, RMSLE, growth error | Wen, Jaxa-Rozen & Trutnevyte 2022, *Appl. Energy* 325 [V] |
| Noise floor of GB demand "truth" | not quantified in Wilson et al. 2021 [V] (the 4% of v1 is unsupported); to measure | Wilson et al. 2021 ESPENI |
| Carrier generation, PyPSA-Eur Germany 2018 | up to ±40% per carrier; fixing cross-border flows gives the best fit | Unnewehr et al. 2022 [V] |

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
| Many weather years; benchmark time aggregation against hourly; chronology for storage | Pfenninger 2017 (GB, 25 years) [V]; Poncelet 2016 [V]; Kotzur 2018 [V]; Hilbers 2019 (UK, 36 years) [V] | Phase 4 temporal rungs; capacity-expansion phase (LDES) |
| Representative weather years if fewer than all are used | Bell & Staffell, audit of BID3 for National Grid, 2016 [V] | PLAN.md, Decisions of 2026-12-20, item 5 |

## Temporal resolution: what is quantified

- 3-hourly vs hourly in PyPSA-Eur expansion: total cost −0.35%; batteries and offshore wind slightly
  underestimated, PV and hydrogen storage overestimated; 6-hourly exceeds 2.5% (Neumann et al. 2023,
  *Joule*, "The potential role of a hydrogen network in Europe", arXiv:2207.05816, supplementary Fig. S31
  [V]). The same study puts one node per country at −4.3% in cost against 181 regions. This is the closest
  thing to a quantified justification for the 3-hourly default; no PyPSA-Eur paper is dedicated to it.
- "The model is most sensitive to the temporal resolution": hourly to 12-hourly moves cost by up to
  almost 13 EUR/MWh, against under 4 EUR/MWh for 45 to 128 nodes; no batteries are built at resolutions
  coarser than 6h, so resolution should be finer than 6-hourly when daily storage is modelled (Schyska
  et al. 2021, *Joule*, arXiv:2007.09956 [V]).
- GB, 25 weather years: downsampling reduces installed offshore wind in high-renewable cases; 6h cannot
  represent the solar day; few-year results are unreliable (Pfenninger 2017 [V]).
- LP planning model vs unit commitment: operating cost underestimated by 3–53%, rising with renewable
  share; temporal detail matters more than operational detail (Poncelet et al. 2016 [V]).

## Searched and not found (2026-12-20)

- Quantified validation for Dispa-SET (a Belgian historical run described as "fairly good" agreement,
  JRC 2015, no metric), ELMOD, DIETER, EMMA and highRES: none found.
- NESO/Aurora/AFRY: only National Grid's BID3 material (the 2017 backcast and the 2016 audit, both read).
  No Aurora or AFRY validation statement is public.

## Time aggregation and weather years (read 2026-12-20)

- **Kotzur et al. 2018** [V]: typical days modelled independently cannot exchange energy, so seasonal
  storage is lost; independent days keep "an offset 2%" in cost share even at 365 days. With linked
  inter-period states the error "converges to zero" above 12 typical days; the island system's design
  stops changing after 27 typical days, with annual cost within 2% of the full series; ~90% less compute.
- **Hilbers et al. 2019** [V]: Calliope, 36 years of UK demand and wind (no storage in the model).
  "92% of individual-year model runs underestimate optimal peaking capacity, with a median
  underestimation of around 20%"; single-year wind overestimates the 36-year optimum by ~15%; a design
  from a random year has "a 50% chance of at least one hour of supply capacity shortage in another".
  Importance subsampling fixes this at low cost but "scrambles the order of timesteps", so it applies
  only to models without storage or ramping.

## Observed data: method papers

- **ESPENI (Elexon Sum Plus Embedded Net Imports)**: Wilson, Sharma, Day & Godfrey 2021, "ESPENI: A method
  to calculate Great Britain's half-hourly electrical demand from publicly available data",
  arXiv:2006.15717v2, doi:10.48550/arXiv.2006.15717 [V, abstract]. Sums ELEXON's metered transmission
  generation, NESO's estimates of embedded wind and solar, and interconnector flows into half-hourly GB
  demand. Upstream's demand input (`observed/catalog.yaml`, id `espeni`); its noise floor is not quantified
  (see the table above).

## Not verified

- None outstanding.
