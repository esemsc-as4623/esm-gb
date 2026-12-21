# Validation plan: how well does a GB model represent the GB system?

Status: draft v4, 2026-12-20. Decisions so far: Tier B starts with CP30 2030 under upstream's tolerances;
the TYNDP GB node is a routine third reference; expansion plans are judged by §2d, not by backtests; the
open questions of v3 are settled in "Decisions of 2026-12-20" at the end (price target MID, no BM
validation, 2019–2025, NESO stress definitions first, ERA5 weather years 2010–2025, CP30 as the baseline
plan). v4 also folds in the literature read in full on 2026-12-20 (`LITERATURE.md`).
 v1 (2026-12-17) reviewed PyPSA-GB at `8e084af`: its validation code
(`scripts/market/validate_*.py`, `scripts/analysis/deep_dive_validation_*.py`), the executed
`notebooks/validation_2020_two_step_dispatch.ipynb`, how its inputs are built, and our own
`Runtime_2020_zonal_1y` run. v2 adds:
- the move to upstream v2.3.0 and PyPSA 1.2.4;
- the tooling now built (leakage declarations, raw ELEXON data, `esm-score`, the out-of-distribution
  period pipeline);
- short train/test windows instead of whole years;
- published "good enough" ranges (`validation/LITERATURE.md`);
- the principles open-TYNDP uses to benchmark a PyPSA-Eur model against an official planning study (§2c).

Code references in §1 are to `build/PyPSA-GB` at `8e084af` unless marked v2.3.0; line numbers may have moved.

**Question.** Before using the model for capacity expansion, LDES or marine studies, we need to know
which behaviours of the GB system it reproduces, how well, and at which spatial and temporal
resolution. Model behaviours that we did not feed in directly must be checked against observations
from periods that were not used to tune the model.

**Three kinds of evidence**, because no single one can establish trust for capacity expansion:

| Tier | Compared with | Establishes | Borrowed from |
|---|---|---|---|
| **A. Historical backcast** | Observations (ELEXON, NESO), out of sample | The dispatch mechanics and price formation are right, given the system that existed | Backcast literature (Beran 2019, Abuzayed 2025, Karkossa 2026) |
| **B. Planning-study benchmark** | An official study's own model outputs (NESO CP30 and FES 2025; TYNDP 2024 for the GB node), with inputs harmonised | The model reproduces an accepted planning analysis when given the same assumptions; every difference is explained | open-TYNDP (§2c) |
| **C. Tests on outputs alone** | The model itself at other settings | Results do not hinge on resolution, weather year or a single optimum; coarse plans are feasible in detail | PyPSA-Eur (`LITERATURE.md`) |

Tier A is the only test against reality, but only for the past. Tier B is model-to-model agreement: the
reference is itself a model (TYNDP's is an average of five), so agreement is not truth, and it tests
whether our setup can stand in for the accepted one. Tier C needs no observations at all.

**Tiers A–C establish whether the model can be trusted. They do not say whether an expansion plan is
good.** Cost optimisation does not reproduce the real transition: Trutnevyte (2016, *Energy* 106:182,
doi:10.1016/j.energy.2016.03.038) found the real UK electricity system of 1990–2014 deviated from the
cost-optimal path by 9–23% in cumulative system cost. Today's grid is not cost-optimal, and future grids
will not be either. So a plan is judged on its own terms, by how it behaves under stress it was not
planned for, compared with other plans (§2d). This is the split finance makes between validating a
pricing model and judging a strategy that uses it.

---

## 1. What upstream does

### Good, and worth keeping

- **There is real validation machinery.** It covers:
  - a two-stage market: a wholesale copperplate solve, then a balancing-mechanism (BM) redispatch on the full network;
  - BM bids and offers from ELEXON;
  - NESO day-ahead boundary limits;
  - comparisons against several observed sources: BOAV/BOALF volumes, MID and system prices, B1610 per-unit output, NESO thermal constraint costs, and ESPENI generation by fuel.

  Few open GB models attempt balancing-mechanism and constraint-cost validation at all.
- **v2.3.0 adds a planning-study benchmark** of the open-TYNDP kind, for CP30 2030
  (`scripts/CP30/*validation*.py`, `config/defaults/source/CP30.yaml` `validation:`):
  - Stage 1 energy against CP30 ES1, with warn and fail tolerances (generation 10% / 15%, interconnectors
    10% / 20%, demand 0.5%);
  - the price duration curve against CP.32 (25% at P1–P90);
  - balancing volumes and cost against CP.18 and NESO's £3,570m;
  - build-time energy checks, so capacity can match while energy is wrong (a 26 Sep 2026 audit found onshore
    wind 78.6 against 70.2 TWh).
  It is the starting point for Tier B (§2c, Phase 6).
- **Twelve monthly 2020 runs** plus a full-year run, with sensitivity variants (line overrides,
  strict boundary mapping, soft SEIMP, BM timestep). Running sensitivities like these is the right habit.
- **The authors are candid about the gaps.** The 2020 notebook concludes that BM volumes are "materially
  under-represented", that coal and pumped storage are the clearest gaps, and that the model is fit only
  for "directional" use. `calibrate_wind_profiles.py` itself explains why ESPENI wind, which is net of
  curtailment, is the wrong target for calibrating wind.
- **The observed data is already wired in**: ESPENI 2008–2025, ELEXON BOD for 2020 (3.7 GB), a
  calibration cache for 2020–24 (MID, PN, renewable bids, BMU registry, system prices), and NESO
  day-ahead constraint flows and limits from Oct 2019 to Apr 2026. v2.3.0 adds NESO constraint
  breakdowns and thermal constraint costs for 2019–20, 2020–21, 2023–24 and 2024–25 (`data/validation/`).
- **Unit-level mapping between ELEXON BM units and model generators** exists and is reusable for
  scoring per-unit and per-region results.

### Problems

**1. The validation is largely circular.** In the `Validation_*2020` scenarios, most compared
quantities are fed in from the same 2020 data they are scored against:

| Model quantity | How it is set | Scored against |
|---|---|---|
| Demand | ESPENI `TOTAL_ESPENI`, 2020 (`scripts/demand/load.py:2703`) | ESPENI demand |
| Nuclear output | Availability = ESPENI 2020 nuclear *output* ÷ capacity, at £10/MWh, so it always runs at that limit | ESPENI nuclear; "hourly r ≥ 0.8" |
| Embedded solar and wind | ESPENI NGEM series. Embedded solar = observed − modelled, floored at 0, so total solar is pinned to observed (`integrate_renewable_generators.py:2002-2140`) | Solar and wind totals |
| Interconnector flows | Fixed to ESPENI 2020 flows in both stages (v2.3.0: `interconnectors.historical_flow_mode: fixed`) | Interconnector net import |
| Thermal marginal costs | Per unit and per day, inferred from **2020** MID prices and PNs (`calibrate_daily_mc.py:427`, `cal_year = modelled_year`) | Model price vs **2020** MID (→ SMP/MID = 1.00) |
| Biomass | Availability 0.53 = "ESPENI actual / installed"; subsidy "tuned to match observed ESPENI dispatch" (v2.3.0: `thermal.availability_factors`, `marginal_costs.biofuel_subsidy`) | ESPENI biomass (→ 1.09) |
| Wind and solar factors | A different factor per **month**, to 7 significant figures, no script that produces them (v2.3.0: `config/studies/validation_2020/`) | Monthly wind and solar totals |
| BM bids and offers | ELEXON BOD for the same days (`elexon_data.py:1905`) | BM prices; scorecard vs the same BOD medians |
| Boundary limits | NESO day-ahead limits for the same half-hours; `SSHARN_SPARSE_GATE_FIT` "fitted against January and June NESO SSHARN" | Boundary utilisation and exceedance against the same limits |

Calibration and evaluation both use 2020. There is no hold-out year, no hold-out month, and no
cross-validation. The 2021–24 `Historical_*` stress scenarios are never compared with anything.

These are now machine-checked: `models/pypsa-gb/observed_inputs.yaml` declares each of them, and
`esm-score` marks any comparison whose target was fed in for the same period as **leaked** (§2b).

**2. Totals and means are scored, not timing or shape.** Almost every metric is a period-total or
period-mean ratio. Prices are the only time-series check, and the only correlation reported is in one
script (hourly SMP r = 0.66, which fails its own 0.70 target). Nothing is scored on:
- duration curves or ramps;
- price spreads or volatility (model price std is £9 against £18 observed, and the model has no
  negative prices against 161 negative-price hours observed);
- the spatial pattern of curtailment, redispatch or constraint costs.

**3. The metrics are inconsistent, and some comparisons are wrong.**
- The BM-cost benchmark is a hard-coded "NESO published" £1.4bn for 2020 with no citation. It is
  compared against model cost annualised linearly from one week or one month.
- Two upstream scripts give incompatible pass bands: 0.05–0.25× (full-year) and 0.86–1.07× (January).
- `model_neso_ratio` divides *all* model BM cost by NESO *thermal* constraint cost only.
- B1610 covers only BM units (35–65% of generation) but is compared with the model's *total*.
- "Model utilisation" of a boundary is mean signed flow ÷ mean limit, so flows in opposite
  directions cancel.
- Observed boundary "flows" are NESO day-ahead forecasts, not outturn.
- `deep_dive_validation_jan2020_full.py:578-616` hard-codes its verdict text.
- The docs point to `scripts/validate_scenarios.py`, which does not exist.
- No test asserts any validation metric.

**4. Some inputs are weak or not reproducible**, independently of validation:
- **Hydro profiles are synthetic and random:** `np.random` with **no seed**
  (`generate_hydro_profiles.py:107-191`). Two runs of the same scenario differ, and hydro comes out
  0.55× observed. (To recheck in v2.3.0, which models large hydro as reservoir-constrained.)
- **Renewable capacity comes from REPD July 2025, operational sites only.** Sites decommissioned
  before 2025 are missing from historical years (survivorship bias). Sites whose date cannot be
  parsed are kept.
- **The network is ETYS 2024 at winter ratings all year,** used for 2020. There is no seasonal rating
  and no N-1 margin other than the NESO boundary limits.
- **Demand is split across buses with 2024 FES weights,** and every bus has the same half-hourly shape.
- **Hard-coded 2020 fuel prices with no source** (gas £12/MWh_th, carbon £43/t).
- **Hand-set adjustments:**
  - coal +£15/MWh;
  - marginal-cost floors;
  - bid/offer markups tuned to ELEXON medians;
  - 11 Highland line ratings set by hand for January;
  - lines below 220 kV unconstrained in the BM.
- **Unit-commitment data has wrong units:** `data/generators/generator_data_by_fuel.csv` gives `p_min_pu`
  in % (coal 35.7) and minimum up and down times in what look like minutes. The MILP rung is unusable
  until this is fixed.

**5. Upstream's defaults and its validation configuration are different models.** Our
`Runtime_2020_zonal_1y` run uses upstream defaults. Compared with ESPENI 2020 (TWh):

| | Model | ESPENI | Ratio | Likely cause |
|---|---|---|---|---|
| Demand | 279.0 | 275.6 | 1.01 | input |
| Nuclear | 47.39 | 47.41 | 1.00 | input (observed output) |
| Embedded wind | 18.21 | 18.24 | 1.00 | input |
| Transmission wind | 63.28 | 54.70 | 1.16 | no curtailment (zonal), performance factors |
| Solar (all) | 12.48 | 12.06 | 1.03 | pinned by the embedded-solar residual |
| Gas (CCGT + OCGT) | 85.64 | 95.16 | 0.90 | displaced by the rows below |
| of which OCGT | 4.96 | 0.17 | 29× | identical costs for all gas units (below) |
| Coal | 0.00 | 4.38 | 0 | merit order (no calibration) |
| Biomass | 0.00 | 18.00 | 0 | priced out (biofuel subsidy off) |
| Waste, landfill, biogas, sewage | 27.44 | 1.47 ("other") | — | see below |
| Hydro (non-pumped) | 2.43 | 4.31 | 0.56 | synthetic profiles, 406 MW large hydro |
| Imports (gross) | 21.99 | 22.84 | 0.96 | input |

  The small "other" plant (27.4 TWh) is the most important item. ESPENI `TOTAL` contains metered
  generation plus embedded **wind and solar** only. Output from other embedded plant, such as
  landfill, AD, sewage, small energy-from-waste and CHP, is already netted out of that demand. Adding
  these plants as generators on top of ESPENI demand double-counts them. In this run that displaces
  roughly 26 TWh of biomass, coal and gas.

  Upstream's validation configuration caps these plants (availability 0.15, waste 0.8). That
  shrinks the error but does not remove the mismatch in the definitions. It must be fixed in how
  demand is defined, not by tuning.

**6. Hourly scoring of `Runtime_2020_zonal_1y`** (upstream defaults at `8e084af`, PyPSA 1.2.4; `esm-score`
against ELEXON FUELHH, AGWS and MID; leakage status from declarations):

| | Ratio | Hourly r | Status |
|---|---|---|---|
| Nuclear, solar, interconnectors | ≈ 1 | ≥ 0.99 | **leaked** (fed in) |
| Gas | 0.90 | 0.97 | clean |
| OCGT | 29.7× | – | clean |
| Wind offshore (AGWS) | 1.08 | 0.92 | clean |
| Coal, biomass | 0 | – | clean |
| Hydro | 0.56 | 0.14 | clean |
| Pumped storage (net) | – | 0.16 | clean |
| **GB price** | mean £65.2 vs £33.5 | **0.28** | clean; std ratio 0.24, 0 vs 161 negative periods, daily SMAPE 0.69, skill vs seasonal naive −2.08 |

- **The pinned inputs score almost perfectly; everything else does not.** Published fuel-price-driven
  backcasts reach hourly price r 0.85–0.96 in normal years (`LITERATURE.md`); 0.28 is far below.
- **The default cost formula was broken, and empirical calibration hid it.**
  - **Efficiency.** Every thermal unit had efficiency 0.5 (the placeholder when data is missing). All 36
    CCGTs and 9 OCGTs therefore cost the same £65.97/MWh, the GB price was £66 in 88% of hours, and the
    barrier solver shared the tie across all gas units, hence OCGT at 29×. **Fixed by our patch 0006**
    (carrier efficiencies on the historical path, CCGT 0.49, OCGT 0.35; per-unit file optional).
  - **Carbon.** The emission factors were per-MWh_e lifecycle figures applied per MWh_th and divided by
    efficiency again, so gas carbon cost was about 2.6× too high. **Fixed upstream in v2.3.0** (gas 183
    kg/MWh_th gross CV). 2020 formula costs now: CCGT £40.5, OCGT £56.8, coal £57.4/MWh.
  - **Why it stayed hidden.** The `Validation_*` configuration rescales the formula with an empirical
    per-carrier factor fitted to the same year, which cancels the error in-sample. The carbon share of
    cost changes from year to year (£43/t in 2020, £88/t in 2022), so that factor cannot transfer.
    Calibration hiding structural errors is exactly why the testing must be out of sample.
- **The zonal network never congests in this run.** All 20 GB zones have the same price in every hour,
  and no wind or solar is curtailed. Zonal at this setting cannot be scored on spatial metrics at all.
- **Solver settings matter for prices.** The run used barrier without crossover, tolerance 1e-4 and
  `BarIterLimit 200`. Before prices are scored, duals should be checked against a run with crossover
  on.

**Verdict.** As set up for validation, PyPSA-GB reproduces 2020 annual energy and mean price, mainly
because 2020 data is used to build it. **Its ability to predict anything it was not given has not
been tested.** It is predictive ability that matters for capacity expansion: in planning runs,
nuclear, interconnectors and marginal costs cannot be fixed to observations.

The biggest risk for our intended uses is **price and scarcity shape**. A price series with a quarter
of the observed volatility, no negative prices, and pumped storage at 0.32× will undervalue storage and
flexibility. That would bias the LDES and capacity-expansion results directly.

---

## 2. Principles for our validation

1. **Validate the configuration we will use.** Planning runs cannot fix nuclear output,
   interconnector flows or daily marginal costs to observations. The model we score must use only
   inputs that also exist in a planning run.
2. **Divide every input into exogenous forcings and model predictions, and only score predictions.**
   - **Allowed forcings** (known or assumed in planning too):
     - weather;
     - demand, defined consistently;
     - installed capacity at that date;
     - fuel and carbon prices;
     - *declared* availability and outages (REMIT), not output;
     - network capability;
     - foreign prices for interconnectors.
   - **Never forcings:** the output of any unit or fuel, interconnector flows, GB prices.
   - Every run writes its declarations; a metric whose target was fed in is reported as leaked, not as
     skill (§2b).
3. **Out of sample, in short windows first.** Fit every calibrated parameter on training windows and score
   on held-out windows that are deliberately out of distribution (§2a). Whole-year leave-one-year-out
   comes later, for the configuration that survives. No parameter may vary by month.
4. **Shape, timing and space, not just totals.** Score:
   - duration curves;
   - hourly errors and correlation;
   - ramps;
   - price distributions and spreads;
   - curtailment and constraint costs by region and boundary.
5. **Measure skill against simple baselines.** Report each score next to:
   - a seasonal-naive forecast (the same hour a week earlier; Lago et al. 2021);
   - a merit-order stack: copperplate, no storage, the same inputs;
   - our coarsest rung, zonal.

   Skill = 1 − error(model) ÷ error(baseline). A resolution step is worth its cost only if it adds skill.
   Differences between rungs are tested for significance (Diebold–Mariano), not read off point values.
6. **Fix acceptance criteria before running.** Thresholds follow from each use (§5), start from published
   ranges (`LITERATURE.md`), and are committed before results are seen. Splits are committed too
   (`validation/periods.yaml`, its output manifest).
7. **Keep it model-agnostic.** Observed data → loaders → tidy tables ← model adapters
   (`runs/*/outputs/<scenario>/`). The metrics code never imports PyPSA.
8. **Report normal and stressed periods separately** (Abuzayed 2025; Karkossa 2026). A model can be
   good on average and wrong exactly when the system is stressed, which is when capacity and storage
   decisions are made.
9. **The main forcing is the fuel and carbon price series.** Karkossa et al. (2026) found PyPSA-Eur's
   hourly price SMAPE falls from 53.5% to 21.3% when static fuel prices are replaced by daily or weekly
   ones. That provider comes before any other calibration.

---

## 2a. Short windows: train on ordinary weeks, test on out-of-distribution weeks

Whole-year training and testing is too slow to tell whether a change helps. As in ML, we fit on a set
of ordinary weeks and test on held-out weeks that are deliberately unusual, within the same year, then
across years:

- **Detection** (`esm-periods`, `src/esm/periods/`, config `validation/periods.yaml`): every observed
  signal × several methods → flagged hours → events → 7-day candidate windows scored per category.
  - **Signals** (ELEXON raw data only): demand, wind, solar, residual load, VRE capacity factor, MID price,
    daily price spread, system price, net imbalance volume, gas share, net interconnector import.
  - **Methods:**
    - quantile (the naive baseline);
    - residual from a holiday-aware climatology (month × hour × working day), robust z;
    - MSTL remainder (daily and weekly seasonality);
    - EWMA of the climatology residual, scaled by its own robust spread (the textbook limit flagged
      20–50% of hours because hourly residuals are autocorrelated);
    - Prophet intervals with UK holidays;
    - VMBT droughts (Kittel & Schill) on the VRE capacity factor.
  - Detection runs per calendar year, so regime shifts between years are not called anomalies. Every
    method now flags 0.2–9% of hours.
- **Categories:** dunkelflaute (VRE CF, residual load), high price (price, spread, system price), grid
  stress (imbalance, system price), demand, high wind (a congestion proxy until boundary data is in),
  interconnector.
- **Splits** (`splits.yaml`): per year, the most out-of-distribution window per category is a test
  window. Eight of the least unusual windows, spread over the year, are training windows. A 7-day
  buffer separates them. The output manifest records the config hash, the ELEXON data hashes and the git commit.
- **Leakage.** Choosing test windows from observed outcomes is stratification, like choosing a test set;
  no observed value enters a model through it. Any provider or calibration declares its training
  windows, so a test window that overlaps them is reported as leaked.

**First result** (`data/derived/periods/2026-12-18/`). The top windows per category, across all years,
match known events:

| Category | Top windows (start, score) | Known events |
|---|---|---|
| Dunkelflaute | 2024-12-08, 2024-12-23, 2023-11-29, 2022-12-09, 2024-11-03 | Dec 2024 and early Nov 2024 Dunkelflaute; Dec 2022 cold, still spell |
| High price | 2021-12-17, 2022-08-23, 2021-09-09, 2020-12-03, 2024-12-09 | Gas crisis (Sep and Dec 2021), Aug 2022 |
| Grid stress | 2021-12-17, 2025-03-28, 2022-12-10, 2022-08-23, 2023-09-21 | |
| Demand | 2022-12-11, 2022-12-25, 2021-12-29, 2023-11-30, 2023-12-27 | Dec 2022 cold snap; Christmas weeks (to separate) |
| High wind | 2024-12-16, 2024-11-20, 2024-04-06, 2024-01-20, 2023-12-18 | Storm Isha (Jan 2024) |
| Interconnector | 2019-12-02, 2024-01-09, 2020-06-23, 2019-07-20, 2020-05-18 | |

Still to fix:
- Christmas and New Year weeks need their own category, or should be excluded from "demand".
- Prophet should not fit a yearly cycle when given one year at a time.
- Boundary-level congestion needs NESO constraint data (§4), to replace the high-wind proxy.

**Use.** A change to the model is scored on the training windows of one year (does it fit?), then on that
year's test windows (does it generalise to stress?), then on other years' windows. Each is one week at
zonal or clustered resolution: minutes to hours, not days.

---

## 2b. Pinned inputs vs fitted parameters, and the ML layer

In an optimisation model, dispatch is an *output*. What can be fitted are the parameters that drive
it. Every pinned input is replaced by one of:

| Input today | Problem | Replacement | Fitted from (training windows only) |
|---|---|---|---|
| Nuclear = observed output | Leaks dispatch decisions (e.g. Sizewell B paid to halve output, 2020) | Declared availability (REMIT/UOU2T) as a forcing; seasonal statistical availability for planning | REMIT history |
| Interconnector flows fixed | Flows are a market outcome; fixing them removes about 20 TWh of price response | Endogenous links priced against foreign day-ahead prices (v2.3.0 has `historical_flow_mode: market_coupled`), or a learned price-response curve per link | ENTSO-E prices and flows |
| Wind/solar factor per month | Absorbs curtailment and any other error | A constant bias correction, or one that depends on weather (wind-speed bin, direction), fitted to output **before** curtailment (B1610 + BOALF added back) | B1610, BOALF |
| Daily costs from same-year MID | Price in, price out | Structural cost (fuel ÷ efficiency + carbon × intensity + VOM), with daily fuel and carbon prices as forcings, per-unit efficiency fitted (patch 0006 reads a unit file), plus an optional ML residual | PN/B1610 + MID, fuel prices |
| Synthetic random hydro | Not reproducible; r = 0.14 | Inflow model from ERA5 runoff/precipitation | B1610 hydro, river flows |
| – (missing) | No scarcity pricing (model max £66 vs £493) | Learned scarcity uplift as a function of margin, reported separately | MID vs margin |

**ML providers** are small, simple models (linear, GBM with monotonic constraints) that sit *outside*
the energy model:
- They write model-neutral input time series (CSV/parquet), so any model in `models/` can consume them.
- They use **exogenous features only**: weather, fuel and carbon prices, demand, declared availability,
  foreign prices. They never use GB prices or GB dispatch from the period being scored.
- They are trained on time-split windows, and each writes a provenance file naming its training windows;
  `esm.validation.leakage` reads it, so a test window that overlaps is reported as leaked.
- Every result is reported twice, *structural only* and *structural + ML*, so the ML cannot hide a
  structural error.
- For future scenarios, the ML residuals cannot be extrapolated. Planning runs use the structural part,
  plus ML parts only where their inputs stay within the training range.

**Leakage system (built).**
- `models/pypsa-gb/observed_inputs.yaml` lists every observed input with the config that switches it on,
  the period it covers and how it enters: `direct`, `fitted` or `tuned`.
- `declare_inputs.py` resolves the rules against the exact merged config of each run (upstream's own
  loader) and writes `observed_inputs.json` beside the outputs. A rule that names a config path that does
  not exist is an error, so an upstream rename cannot switch it off silently.
- `esm-score` refuses to run without declarations. Each comparison is marked **clean**, **leaked**,
  **undeclared**, or **suspect**: clean but near-perfect (r ≥ 0.995, NRMSE ≤ 3%, energy within 1%), the
  canary for an undeclared leak.

**Attribution of error.** Each replacement is a switch. At zonal, 2^k combinations per window are cheap,
so run the full factorial for the 4–5 main switches. Report the main effect of each switch on each
metric family, and the interactions (Shapley-style shares). That isolates how much of the remaining
error each pinned input was hiding.

**Years.** Fit on 2020 and test on 2021–2025, and also leave-one-year-out, once the window tests pass.
2020 is abnormal (COVID), and 2021–22 flipped the gas/coal merit order. A cost model that carries over
into 2022 is strong evidence. ELEXON data for 2019–2025 is now fetched (§4).

---

## 2c. Principles borrowed from open-TYNDP (Tier B)

open-TYNDP (Open Energy Transition, built on PyPSA-Eur) is the current reference for showing that a
PyPSA-Eur capacity-expansion setup can be trusted. It reproduced ENTSO-E's TYNDP 2024 Scenario Building
and cost-benefit analysis (National Trends, 2030 and 2040, climate year 2009). It now tracks TYNDP 2026
(NT+). Sources: open-tyndp.openenergytransition.org (results, methodology, FAQ); the repository's
`config/benchmarking.default.yaml`, `scripts/sb/make_benchmark.py` and `scripts/cba/make_cba_benchmark.py`.
What it does, and what we take:

1. **Reproduce an official study before extending it.** open-TYNDP "focuses on replicating" TYNDP
   before any independent development. Then it froze that version on a branch (`tyndp-2024`, v0.9.2)
   before moving on.
   **Decided (2026-12-19):** CP30 2030 first, with upstream's tolerances; the TYNDP 2024 GB node as a routine
   third reference on every Tier B run.
   **For us:** reproduce NESO's **Clean Power 2030** (CP30, Further Flex and Renewables) and one **FES
   2025** year with PyPSA-GB before using it for our own expansion runs. Upstream v2.3.0 already builds
   both (`config/studies/cp30_2030`, `fes2040`, `fes2050`). Tag the reproduced state in esm-gb.
2. **The primary reference is the study's own model outputs, not the narrative report.** open-TYNDP
   compares first against TYNDP's hourly Market Model output files (Plexos, per node). The Scenarios
   Report is secondary, because it adds "further data processing and aggregation steps".
   **For us:** CP30's data tables (ES1 energy, CP.32 price duration curve, CP.18 and CP.08 balancing)
   and the FES 2025 Data Workbook, not the report text. For an independent cross-check of GB in a
   European context, use the TYNDP 2024 Market Model outputs for the GB node (`UK00`).
3. **Harmonise exogenous inputs only, never optimised variables.** open-TYNDP uses TYNDP's own inputs:
   PEMMDB plant data, PECD capacity factors and hydro inflows, NTCs and the node list. Where a public
   input disagrees with a value the reference fixed (H2 demand, reference grid, maintenance profiles),
   it takes the reference's value "for ensuring a consistent assumption versioning".
   **For us:** harmonise demand, capacities at date, weather year, fuel and carbon prices, and
   interconnector capacities to the study. Never adjust dispatch, prices or flows. List every
   harmonisation in the deviation register.
4. **One standard metric suite, the same everywhere.** open-TYNDP computes, per benchmark table, per carrier,
   by node and by country (Wen, Jaxa-Rozen & Trutnevyte 2022, Table 1):
   - sMPE (signed bias), sMAPE and sMdAPE (shares, bounded by 2);
   - RMSLE;
   - growth error between planning years;
   - a count of pairs missing on either side;
   - a pooled "total (excl. time series)" row.
   There is no composite score. Hourly reference series are averaged to model snapshots first.
   **For us:** implemented as `metrics.benchmark_metrics` and `metrics.growth_error` with open-TYNDP's
   conventions (ε = 1e-6), so numbers are comparable. Used for Tier B and for annual tables in Tier A.
   Hourly series keep the Tier A metrics.
5. **Benchmark tables cover the whole system, not one output.** open-TYNDP's tables:
   - power capacity and generation by carrier;
   - electricity demand, including prosumer and EV;
   - hydrogen and methane supply and demand;
   - biomass and imports;
   - electricity and hydrogen prices;
   - cross-border flows;
   - hours with demand shed.

   **For us** (electricity only): capacity and energy by carrier, demand, curtailment, interconnector flows
   per link, the price duration curve and hours at zero or negative price, balancing volume and cost,
   emissions, and unserved-energy hours.
6. **Exclude scarcity-coupled hours from price comparisons.** open-TYNDP compares prices also without hours
   set by load shedding (`exclude_coupling_effects`, threshold from VOLL). **For us:** report price
   metrics with and without hours at VOLL or scarcity prices.
7. **Explain every deviation.** "All remaining deviations ... are documented and traceable to specific
   modelling choices", e.g. nuclear outage schedules, PECD capacity factors, an endogenous instead of
   fixed H2 price, or a technology left out. **For us:** a deviation register
   (`validation/deviations.yaml`): indicator, size, cause, the modelling choice behind it, and status
   (accepted, to fix, upstream issue). A deviation with no entry is a failed benchmark, whatever its size.
8. **Version and publish the benchmark with every release, and run it in CI.**
   - Benchmark outputs (per-table CSVs, KPI files, plots) go to Zenodo with each release.
   - The test workflow runs a reduced Scenario Building and cost-benefit solve, plus the benchmark, on
     every push.

   **For us:**
   - every validation run writes its scorecard into `runs/<id>/`;
   - a small benchmark (one zonal week) runs on the HPC for every change to `models/pypsa-gb/` before it
     is merged;
   - the scorecards of a tagged model version are kept together.
   - releases follow `validation/PUBLISHING.md` (`esm-release`): open-TYNDP's layout plus resolved configs,
     leakage declarations, pins, data checksums, thresholds and the deviation register.
9. **Use several weather years, weighted.** The cost-benefit analysis uses three climate years (2009,
   2008, 1995), weighted. **For us:** this is already Tier C. For CP30 use NESO's weather year, and
   report the spread across other years separately.

What open-TYNDP does **not** do, and we add:
- **No pass or fail thresholds.** Its agreement is described in words ("closely matches", "broadly
  comparable"). We pre-register thresholds (principle 6). Upstream's CP30 tolerances are a start:
  generation 10% warn and 15% fail, price percentiles 25%.
- **No test against observations.** TYNDP is a projection. Our Tier A backcast covers that.
- **Agreement with a multi-model average is not truth.** TYNDP's cost-benefit values are averages of five
  models with outliers removed. Read Tier B as "our setup can stand in for the accepted one", not as
  accuracy.

---

## 2d. Judging expansion plans when the real world is not the target

A backtest certifies the dispatch engine (Tier A). It cannot score a plan, because nothing real follows
the plan, and the real system it might be compared with was not built to minimise cost. We judge
plans the way other fields judge decisions whose outcome cannot be observed in advance:

| Field | Problem it shares with ours | What we borrow |
|---|---|---|
| **Finance: risk management** | A model used to value positions is validated against history; the portfolio is judged on risk, not on fitting history | **Tail metrics:** VaR and CVaR (expected shortfall) of system cost, unserved energy and curtailment across an ensemble. **Stress tests** with prescribed adverse scenarios, as the Bank of England and the Fed set them, not just the expected case. **Drawdown**: the deepest storage depletion and how long it lasts. |
| **Finance: strategy backtests** | A strategy tuned to one history overfits (Bailey & López de Prado: probability of backtest overfitting, deflated Sharpe ratio) | A plan optimised on some weather years is judged on **held-out weather years**. We report the **generalisation gap**, and cross-validate over weather years (combinatorially, as in CSCV). |
| **Finance: portfolio theory** | Legacy holdings are not optimal; decisions are increments; diversity reduces risk | **Brownfield**: plans start from the system as it is (2025 plus committed projects) and are judged as increments. A **cost–risk frontier** (Awerbuch's generation portfolios). Supply **diversity** (Shannon or Stirling index). **Real options**: the value of staging and keeping choices open. |
| **Decision-making under deep uncertainty** | Probabilities of futures are unknown | **Regret** against the best plan in hindsight, per condition, with mean and minimax. **Robust decision making** (Lempert): find the conditions under which a plan fails (scenario discovery). **Satisficing**: meets the standards in X% of conditions. |
| **Near-optimal analysis** (Trutnevyte 2016; DeCarolis; Neumann & Brown) | The real outcome lies in the near-optimal space, not at the optimum | Explore the space within a cost slack ε. Report how much stress can be removed within that slack, as a **Pareto frontier of cost against stress**. **Envelope test:** the smallest ε whose near-optimal space contains the real 2025 system and the CP30 plan. A small ε means the model represents what planners actually chose. |
| **Reliability engineering** | Adequacy standards exist; failures are rare and severe | **LOLE** (the GB standard is 3 h/yr) and **EENS**. **N-1** on boundaries. The **resilience trapezoid** (Panteli & Mancarella): how deep, how long, how fast to recover. |
| **Hydrology and insurance** | Design for rare events whose frequency matters | **Return periods** (1-in-10, 1-in-20 years) and **exceedance curves** of event severity. With 16 weather years (2010–2025), return periods beyond about 1-in-16 years are not estimable; extreme-value fits on hourly exceedances only. |
| **Climate science: event storylines** | Rare, high-impact events matter more than averages | **Replay observed stress events on future systems:** the Dec 2022 cold snap, the Nov–Dec 2024 Dunkelflaute and Storm Isha, with the weather and demand shape of those weeks (§2a windows) on the 2030 or 2035 plan. |

**How a plan is evaluated.**
1. **Plan** on a training set of conditions: weather years W_train, central demand. Each plan declares its
   planning years, so the leakage system treats them like training windows.
2. **Fix the plan's capacities and re-dispatch** it over a held-out ensemble:
   - weather years W_test 2010–2025 (pre-built cutouts cover 2010–2024; 2025 from the Copernicus CDS);
   - demand scaled to P90/P95/P99 peaks;
   - large-unit and boundary outages (N-1);
   - interconnector unavailability (the IFA fire of Sep 2021 as a storyline);
   - fuel-price shocks (2022);
   - the replayed historical stress weeks.
3. **Re-dispatch on the full ETYS network** too (disaggregation feasibility, Tier C), because a coarse
   plan that sheds load at full resolution fails whatever its cost.
4. **Compare plans on the same ensemble**, never against reality:
   - the CP30/FES plan run in our model (the accepted plan; Tier B ensures it is represented faithfully);
   - today's grid plus committed projects;
   - the cost-optimal plan;
   - near-optimal alternatives chosen for low stress.

**Metrics for a plan** (`src/esm/validation/risk.py`; stress thresholds are fixed physical quantities or
quantiles of *observed* history in the training years, frozen before scoring, never quantiles of the
model's own output; definitions in "Decisions of 2026-12-20", item 4):

| Group | Metric | Better |
|---|---|---|
| **Stress frequency and severity** | Stress events per year, hours per year, mean and max duration, depth (MWh beyond threshold), recovery time. Events are runs below a margin threshold, at a boundary limit, at VOLL price, or with storage below 10%. Exceedance curve of event depth; 1-in-10 and 1-in-20 year depth | fewer, shorter, shallower |
| **Adequacy** | LOLE (h/yr, against 3), EENS (MWh/yr), loss-of-load events; at P90/P95/P99 demand peaks: residual margin, unserved energy, reliance on imports | lower; LOLE ≤ 3 |
| **Network** | Congestion hours and congestion rent per boundary, constraint cost (£), curtailment (TWh and % of available), how concentrated curtailment is (share on the top 3 boundaries), N-1 violations | lower |
| **Tail risk** | Mean, VaR_0.9/0.95 and CVaR_0.9/0.95 of annual system cost, EENS and constraint cost across the ensemble; worst year | lower; the CVaR/mean ratio shows fragility |
| **Regret** | Per condition: cost(plan) − cost(best plan in hindsight). Mean regret, minimax regret, share of conditions where the plan is best | lower |
| **Generalisation** | Each metric on W_test minus on W_train; cross-validated over weather years | small gap |
| **Near-optimality** | Cost slack used; stress reduction per % of slack; smallest ε that contains the real 2025 system and the CP30 plan | low ε for the envelope; steep stress reduction for little slack |
| **Feasibility and realism** | Load shed and curtailment when re-dispatched on full ETYS; build rates against the fastest historical GB rates; supply diversity index | feasible; build rates within history |
| **Cost-effectiveness** | £ per avoided MWh of EENS, per avoided stress hour, per avoided TWh of curtailment, relative to the cost-optimal plan | lower |

**Questions this answers**, as you put them: can a plan reduce the frequency and severity of high-stress
events? Is the grid resilient to the 90–95th percentile demand peaks? At what cost per unit of avoided
stress? And is the cheapest plan fragile, i.e. a high CVaR/mean ratio or a large generalisation gap?

**Where backtests still matter.** Tier A remains a gate on the *engine*. A model that cannot reproduce
2022 prices and dispatch from fuel prices cannot be trusted to rank plans by their stress behaviour.
Tier B remains a gate on *representation*: the accepted CP30 plan, run in our model, must look like
CP30 before it can serve as the baseline plan.

---

## 3. What to score

The metric families below. Each is computed per run and per window, and aggregated across windows and folds.

| Family | Quantities | Metrics | Observed source |
|---|---|---|---|
| **A. Energy balance** | Annual, monthly and per-window TWh by carrier; capacity factors | Ratio, bias; sMPE/sMAPE across carriers | ELEXON FUELHH, DUKES 5.6 / Energy Trends, ESPENI |
| **B. Dispatch shape** | Half-hourly output by carrier (CCGT, coal, biomass, PS, hydro, wind net of curtailment) | NRMSE, r, bias; duration curves (Wasserstein); ramp distributions; start counts | FUELHH, B1610 per unit |
| **C. Prices** | GB price series | MAE, r, std ratio, P5/P95 and P10–P90 range, slope of price against net demand, spike hours (> £X), negative-price hours, daily spread (max−min), price-duration curve; skill vs seasonal naive; with and without scarcity hours | MID (target); N2EX GB day-ahead from the NESO portal (test windows from 2021-09-20); EPEX not available |
| **D. Flexibility and storage** | PS daily cycles, charge/discharge timing; capture prices of wind, solar and storage | Ratio; r of daily cycle profile | FUELHH PS, B1610 per PS unit |
| **E. Network and spatial** | Curtailment by region and unit; redispatch volume by boundary; constraint cost by boundary; quasi-outturn boundary flows | Ratio, r (daily), rank correlation across regions | BOALF/BOAV per BMU, REF constraint payments, NESO thermal constraint costs by boundary, flows built from B1610 + GSP-group demand (§4) |
| **F. Interconnectors** (only when flows are modelled) | Net flow per link | r, bias, sign agreement | FUELHH INT*, ENTSO-E |
| **G. Adequacy and scarcity** | Tight-margin hours, lowest residual margin, unserved energy | Event match (hit rate) | NESO capacity market notices / EMN, system prices |
| **H. Emissions** | Annual CO2 and carbon intensity | Ratio, r (half-hourly intensity) | NESO Carbon Intensity API, DESNZ |
| **I. Planning-study benchmark** (Tier B) | Capacity and energy by carrier, demand, curtailment, flows per link, price duration curve, balancing volume and cost, emissions; per year and planning horizon | sMPE, sMAPE, sMdAPE, RMSLE, growth error, missing pairs; pooled total | CP30 data tables, FES 2025 Data Workbook, TYNDP 2024 Market Model outputs (GB node) |

**Events.** For each stress window, check whether the model reproduces the defining feature of that
event. For a Dunkelflaute: residual-load peak, gas and OCGT dispatch, price level and storage depletion.

**What "good" looks like** (published backcasts; `LITERATURE.md`):
- **Hourly price:** r 0.85–0.96 and MAE 10–15% of the mean in normal years; r about 0.65 in 2022. Std
  ratio 0.8–0.9, because models are too smooth. Daily SMAPE about 20%.
- **Annual energy:** nuclear and coal within ±2–7%; biomass, hydro and storage within ±7–15%. Gas
  under-dispatched by up to 20% is common.
- **Industry backcasts are in-sample and forced, so they are not a bar to aim for.** BID3 for National
  Grid (2015): mean wholesale price within 0.5%, hourly mean absolute difference 15%, constraint costs
  £276.9m against £260.1m (+6%), with interconnector flows fixed hourly to metered values, FPNs set close
  to history and bid/offer multipliers from same-year data, tuned after a first run overshot (Pöyry and
  National Grid 2017 [V]). The SEM PLEXOS backcasts for the Irish regulators match the multi-year mean
  price within 0.1–3%, after in-sample calibration with an uplift and an interconnector wheeling charge
  that the real market does not have; NERA states there is "no one universal standard" (NERA 2021, 2025
  [V]). Report these as reference rows with their leakage status, as we do for F0.
- **Price spread is the usual failure.** A GB merit-order model at short-run marginal cost gets the mean
  right (£42.80 vs £42.91, 2009–2016) but a P10–P90 range of £7.08 against £24.65/MWh (Ward, Green &
  Staffell 2019 [V]); our 2020 std ratio is 0.24. Their fix (19 bid-spread parameters per quarter) and
  EuroMod's (one spread δ = 0.52, chosen on 2017–2020, cutting price error by 40%; Mendes et al. 2024 [V])
  are fitted parameters: fit them on training windows only and declare them.
- **The "truth" has a noise floor** (ESPENI vs ELEXON demand definitions, embedded generation estimates).
  The figure of about 4% in v3 is not in Wilson et al. 2021 [V]; measure it ourselves from the overlap
  of ESPENI, ELEXON INDO/ITSDO and NESO demand data before using it as a tolerance.

---

## 4. External data

Data already in `build/PyPSA-GB/data/`:
- ESPENI;
- ELEXON 2020 BOD and the ELEXON 2020–24 cache;
- NESO thermal constraint costs and constraint breakdowns (2019–21, 2023–25);
- NESO day-ahead flows and limits;
- CP30 (CP.32, CP.08) and the FES 2025 Data Workbook.

ESPENI is a model *input*, so the validation needs its own copy of the underlying sources.

**Acquired (esm-gb, `observed/catalog.yaml`).** ELEXON BMRS 2019–2025, fetched raw (JSON as returned, sha256
manifest, coverage report with gaps listed, never filled):
- FUELHH and FUELINST: generation by fuel, including interconnectors;
- AGWS: wind and solar;
- DEMAND: demand outturn;
- MID: market index prices;
- SYSPRICE: system prices and net imbalance volume.

Missing half-hours over the period: AGWS 4,631, MID 1,689, DEMAND 510, FUELHH 77, SYSPRICE 16.

| P | Source | Why | Access | Status |
|---|---|---|---|---|
| 1 | **ELEXON B1610 + BOALF/BOAV**, 2019–2025 | Per-unit output; curtailment per BMU; wind before curtailment | open (Insights API) | to fetch |
| 1 | **ELEXON PN** | Unit cost fitting on training windows | open | to fetch |
| 1 | **NESO historic demand** (ND, TSD, embedded estimates, pumping) | A demand definition consistent with what the model counts as generation; independent of ESPENI | open | to fetch |
| 1 | **Daily fuel and carbon prices** (NBP gas, API2 coal, UK ETS/EU ETS + CPS) | The main forcing (Karkossa 2026); replaces in-sample MID-derived costs | ICE/ONS/DESNZ: check terms; DESNZ quarterly fuel prices as an open fallback | to find |
| 1 | **REMIT availability / ELEXON UOU2T** (nuclear, large thermal) | Declared availability as a forcing instead of observed output | open | to fetch |
| 1 | **CP30 data tables** (ES1, CP.18, CP.08, CP.32, capacities) and **FES 2025 Data Workbook** | Tier B references | open (NESO) | partly in upstream `data/` |
| 2 | **TYNDP 2024 Market Model outputs NT 2030 and 2040** (CY2009), **PEMMDB2**, **PECD**, **Line-data**, **Nodes** | Independent Tier B cross-check of the GB node; harmonised inputs | open (ENTSO-E) | user to download |
| 2 | **open-TYNDP benchmark outputs** (Zenodo, per release) | GB-node results of a PyPSA-Eur model on the same TYNDP inputs: a third model in the comparison | open | user to download |
| 2 | **NESO thermal constraint costs and constraint breakdown**, all FYs | Cost by boundary, out of sample; boundary-level stress windows | open | 4 of 6 years in upstream |
| 2 | **REF constraint payments** | Curtailment per wind farm, a check independent of BOALF | open (check terms) | |
| 2 | **ENTSO-E transparency** (foreign day-ahead prices, cross-border flows) | Forcing for endogenous interconnectors; flow validation | registration | |
| 2 | **Sheffield Solar PV_Live** | Embedded solar independent of the NESO estimate | open API | |
| 2 | **DUKES 5.6/5.10 + Energy Trends 5.1** | Annual and quarterly energy and load factors by fuel; capacity at date | open | |
| 2 | **NESO Carbon Intensity API** | Emissions shape | open | |
| 3 | **GSP-group demand** (ELEXON / NESO) | Regional demand → quasi-outturn boundary flows (regional B1610 generation − regional demand) | open | |
| 3 | **Hydro outturn** (B1610 hydro BMUs) and SEPA/EA river flows | Replaces the synthetic hydro profiles | open | |
| 3 | **N2EX GB day-ahead** (NESO data portal, Nord Pool, NESO Open Data Licence; hourly, rolling five years, now 2021-09-20 onwards); **BSUoS/balancing cost breakdown** | Hourly auction price; total balancing cost | open | EPEX GB day-ahead: treated as not publicly available |
| 3 | **Renewables.ninja** | Independent weather-to-power check of the ERA5 profiles | registration | |

**Quasi-outturn boundary flows** are worth building. NESO publishes only day-ahead forecast flows.
Regional net position = metered BMU output in the region (B1610) + embedded estimates − GSP-group
demand. Summed across a boundary, this gives an observed flow that the model was not given. It is
approximate, so validate it first against the NESO day-ahead flows before using it.

---

## 5. What each use needs from the model

Fix thresholds per use, not one pass mark for everything. Draft values start from the published ranges
(§3) and upstream's CP30 tolerances; they are agreed and committed before Phase 3 results are seen.

| Use | Must be right | Family / tier | Draft threshold (to agree) |
|---|---|---|---|
| Capacity expansion: the engine | Residual-load duration curve; capacity factors of thermal plant; curtailment volume; scarcity hours | A, E, G | CF within ±15% per carrier; duration-curve distance below the merit-order baseline |
| Capacity expansion: representation | The CP30 plan, run in our model, looks like CP30 | I (Tier B) | upstream's CP30 tolerances: generation 10% warn / 15% fail (main carriers), interconnectors 10% / 20%, demand 0.5%, price percentiles 25%, balancing volume and cost 15%; every deviation in the register |
| Capacity expansion: plan quality | Stress frequency and severity, adequacy at P90/P95, congestion and curtailment, tail risk, regret, generalisation (§2d) | §2d | relative: a plan must beat the CP30 plan and the cost-optimal plan on stress at a stated £ per avoided unit; absolute: LOLE ≤ 3 h/yr in every test year |
| LDES / storage | Price spread and volatility; PS cycling; multi-day low-wind events | C, D, events | price r ≥ 0.85 (normal windows), std ratio 0.8–1.2; daily spread r ≥ 0.7; PS energy 0.7–1.3; skill vs seasonal naive > 0 in stress windows |
| Network / siting | Curtailment and constraint cost by region and boundary | E; I (CP.18/CP.08) | regional rank r ≥ 0.7; total constraint cost 0.7–1.3; Scotland share within 15% |
| Marine | Profile shape and correlation with wind; output during low-wind events | B, events | assessed separately (no observed GB tidal/wave fleet) |

---

## 6. Work plan

### Phase 0. Audit and fixes before any validation run

Done:
- Upstream pinned to v2.3.0. Eleven patches: thermal efficiencies (0006); solver threads; solver logs and a
  fresh log per solve (0008); the 2020 cutout; two portability fixes; `validation.stage1` as a solve-time
  key (0007); the Zonal interconnector bus mapping (0009); a blank commissioning year taken from the
  register date (0010); optional daily fuel and carbon prices, `marginal_costs.daily_prices` (0011).
- PyPSA 1.2.4, matching the translator. Networks are rebuilt on a version change.
- Leakage matrix as code (`observed_inputs.yaml` + `declare_inputs.py`).

To do:
1. **Patches** in `models/pypsa-gb/patches/`:
   - seed the hydro RNG, or better, replace it with observed hydro shapes (B1610 hydro BMUs) for
     history and a weather-based shape for planning (first check v2.3.0's reservoir hydro);
   - decouple the calibration year from the modelled year (`calibrate_daily_mc.py`), so
     costs can be fitted on training windows;
   - nuclear and thermal availability from REMIT/declared availability instead of ESPENI output;
   - fix the units in `generator_data_by_fuel.csv` (MILP rung);
   - the market's unit-commitment path on PyPSA 1.2.4 (4 upstream tests fail) before any market scenario.
2. **Demand definition.** Define model demand so that every plant counted as a generator is also
   counted in demand. Either add embedded non-wind/solar output to demand (e.g. ND + all embedded
   estimates), or drop those generators for historical years. Check pumped-storage pumping in ESPENI
   `TOTAL` against model storage the same way.
3. **Capacity at date.** Check REPD survivorship against DUKES 5.10 / 5.11 capacity totals by year;
   add decommissioned sites back for history.
4. **Structural cost model.** Cost = (fuel price ÷ efficiency + carbon × intensity) × carrier factor,
   with daily NBP/coal/carbon prices as forcings. Fit efficiencies and carrier factors on training
   windows only (patch 0006's unit file), and keep them constant within a carrier.
5. **The PyPSA A/B check** (`workflows/pypsa_ab.pbs`): the same week under 1.0.7 and 1.2.4 should
   agree to solver tolerance. **Closed 2026-12-20: we stay on 1.2.4.** In three runs (latest
   20261220T125716Z, all ten patches) 1.0.7 builds a network that fails upstream's own pre-solve check
   (43,920 = 5 loads × 8,784 h negative), while 1.2.4 passes it and solves to optimality. No like-for-like
   comparison was possible, so differences from upstream results made on 1.0.7 cannot be put down to the
   PyPSA version alone; we compare against observations, not against upstream's numbers.
6. **Input consistency across rungs.** Every rung of the resolution ladder must get the same inputs, so
   that differences between rungs come from resolution alone. A check (`esm-inputs`, run after
   `finalize_network` for every scenario in a ladder) compares, per rung, against the finest rung and
   against the observed totals:
   - GB demand by carrier, energy and peak, with interconnector export loads (`EU_export`) reported
     **separately**; upstream's "Total demand" sums both, which hid the first finding below;
   - installed capacity by carrier (generators, storage power and energy), and the list of named
     sites over a threshold (e.g. 100 MW) present in one rung and not another;
   - interconnectors: names, capacities, and the observed flow energy each one carries (imports and
     exports);
   - the solve window, the snapshots and the capacity cutoff date;
   - load shedding capacity is excluded (it scales with bus count).

   Tolerances: identical within 0.1% for demand and interconnector energy, identical sets for named
   sites and interconnectors. Anything else is a deviation with a reason, or a failure. The check also
   lists links dropped at build time (any "bus not found" log line fails the check).

   Findings from the first baseline (run `20261219T121817Z_pypsa_gb_baseline_795428`, 2026-12-19):
   - **Moyle was dropped from every Zonal network.** The Zonal rows of `bus_mapping.csv` named the old
     regions (SCOTLAND, NORTH, SOUTH, WALES), which the zonal network (Z1_1…Z17) does not have.
     Landings more than 50 km from a zone centroid fall back to that table; Auchencrosh is 90 km away.
     The nearest centroid would also be the wrong zone (Z4); the polygon containing it is Z6.
     Fixed by patch 0009 (each landing mapped to the zone polygon containing it). The Zonal "missing
     1.05 TWh of demand" was Moyle's export load, not GB demand: GB demand is identical on all rungs.
   - **Upstream's baseline rungs solve different weeks.** Historical_2020_zonal and _reduced solve
     1–7 Jan 2020; Historical_2020_ETYS (and our clustered copy) solve 7–13 Dec 2020. Renewable sites
     enter if operational by the window start, so the December rungs carry East Anglia ONE (714 MW,
     operational 28 Jul 2020) and other 2020 commissionings. The baseline is therefore not a resolution
     comparison; the ladder (Phase 4) defines its own scenarios on shared windows.
   - **NeuConnect** (register date 01/08/2026) had no commissioning year and was kept in the 2020
     networks. Fixed by patch 0010: a blank year takes the register date's year. The Isle of Man
     interconnector (in service since 1999, no date) is still kept, correctly.

### Phase 1. Observed data and loaders

- Done: ELEXON FUELHH, FUELINST, AGWS, DEMAND, MID and SYSPRICE for 2019–2025, raw with manifests; tidy
  loaders; one carrier mapping (`models/pypsa-gb/carriers.yaml`, ELEXON fuel types → canonical carriers).
- Next: B1610, BOALF/BOAV, PN; NESO demand; fuel and carbon prices; REMIT. Then the Tier B references.

### Phase 2. Scoring harness (model-agnostic)

- Done:
  - `esm-score` (`src/esm/validation/`): families A–C and the leakage status, with a scorecard per run;
  - `esm-compare` for run-to-run differences;
  - the benchmark suite (`metrics.benchmark_metrics`, `growth_error`);
  - the first retrofit score (§1, item 6).
- Next:
  - families D–H;
  - the merit-order baseline;
  - Diebold–Mariano tests;
  - per-window scorecards labelled by category;
  - thresholds frozen in a committed file.

### Phase 3. Window backtests, zonal (cheap)

- For one year (2022 first: the merit order flips), score training and test windows from `splits.yaml` at
  zonal, hourly. Then repeat on the other years' windows.
- Show the "forcing ladder" on the same windows:
  - **F0**: upstream-style fully forced (nuclear output, interconnector flows, daily MID costs). This
    upper bound shows what dispatch mechanics alone can do. It is leaked by construction, and `esm-score`
    reports it so.
  - **F1**: costs from fuel and carbon prices (out of sample).
  - **F2**: plus nuclear and thermal from declared availability.
  - **F3**: plus endogenous interconnectors against ENTSO-E foreign prices. This is the planning
    configuration.

  The gap from F0 to F3 is the error caused by things a planning run cannot know.
- Then leave-one-year-out over full years for the configuration that passes.

### Phase 4. Resolution ladder on stress windows

- Spatial rungs: zonal → reduced → GSP-clustered → ETYS.
- Temporal rungs: 3h → 1h → 30 min (the raw ELEXON data is half-hourly, so every rung can be scored).
  Expect 3h to be cheap in cost and expensive in detail: for expansion, 3-hourly changes total cost by
  about −0.35% against hourly but underestimates batteries and offshore wind and overestimates PV, and
  6-hourly exceeds 2.5% (Neumann et al. 2023, hydrogen-network study [V]); hourly to 12-hourly moves cost by
  up to 13 EUR/MWh and no batteries are built coarser than 6h (Schyska et al. 2021 [V]); on a GB model with 25 weather
  years, downsampling cut installed offshore wind in high-renewable cases and 6h cannot represent the
  solar day (Pfenninger 2017 [V]). So score the 3h rung on prices, storage cycling and peak hours, not on
  energy totals alone.
- LP vs MILP (unit commitment). Temporal detail is the larger error for high renewable shares: an LP
  planning model underestimated operating cost by 3–53% against unit commitment, rising with the
  renewable share, and improving temporal detail gained more than adding operational constraints
  (Poncelet et al. 2016 [V]). Run the temporal rungs first.
- Wholesale + network only. The BM stage is not validated (Decisions of 2026-12-20).
- Every rung is a scenario of ours on the same window and the same capacity cutoff (upstream's
  Historical_2020_* rungs solve different weeks), and passes the input-consistency check (Phase 0, item 6)
  before it is scored.
- Score every rung on the same windows plus one full test year, at configuration F3. Plot skill
  against runtime (from `runtime.pbs`) and pick the knee per use (§5).
- Windows: the test windows in `splits.yaml` (§2a), which include Dec 2021 and Dec 2022, Sep 2021, Aug 2022,
  Storm Isha (Jan 2024) and the Nov–Dec 2024 Dunkelflaute.

### Phase 5. Planning-study benchmark (Tier B)

1. **CP30 2030 reproduction** (`workflows/cp30.pbs`: the twelve Stage 1 months and upstream's Stage 1 check; patch 0007 fixes a v2.3.0 parse error that stopped every CP30 Stage 1 run). Run upstream's `cp30_2030` study (its Stage 1 and balancing families, as
   configured upstream). Collect upstream's own CP30 validation outputs. Recompute them as benchmark tables
   with the Wen et al. suite (family I). Open the deviation register.
2. **FES 2025 one year** (2040 or 2050, `fes2040` / `fes2050` studies) against the FES Data Workbook:
   capacity, energy, demand and growth error between years.
3. **TYNDP 2024 GB node, routinely** (inputs downloaded: `data/external/tyndp2024/`). Harmonise PyPSA-GB
   inputs to TYNDP NT 2030 and 2040 for GB (node `UK00`: PEMMDB capacities, PECD CY2009 profiles, reference
   grid NTCs, demand profiles). Compare GB generation, price and flows against the Plexos Market Model
   output, and against open-TYNDP's GB results (Zenodo, still to download): three models on one set of
   inputs. Run it alongside every CP30 benchmark.
   **Which TYNDP cycle.** open-TYNDP's published outputs (v0.10, now in `data/external/tyndp2024/`) are
   for **TYNDP 2026** (NT 2030/2035/2040/2050; GB node `GB00`). Their bundle already holds the TYNDP 2026
   reference values for GB, in tidy form. Our ENTSO-E download is TYNDP 2024 (`UK00`). The routine check
   therefore uses TYNDP 2026 (reference and open-TYNDP from the bundle). TYNDP 2024 is kept for its hourly
   Plexos output and its input data. Harmonising our inputs to TYNDP 2026 needs the 2026 cycle's
   PEMMDB, PECD and grid files.
   **How well the PyPSA-Eur reference model itself does for GB** (open-TYNDP v0.10 against TYNDP 2026,
   GB00): capacities match by construction. Generation sMAPE is 0.49 in 2030 and 0.50 in 2040: onshore wind
   +63%, offshore −23%, hydro and pumped storage −60%, solar +34%. The mean price is €29.6 against €24.7
   (+18%) in 2030 and within 3% in 2040. Over Europe, open-TYNDP's own generation sMAPE is 0.70; its pooled total is 0.21.
   So the gold standard misses GB's generation mix by about 50% per carrier when the capacities match.
   Upstream's CP30 tolerances (10% / 15% per carrier) are much stricter than anything open-TYNDP achieves,
   and are reasonable only because CP30 is a single-model reference whose inputs upstream harmonises closely.
   `esm-tyndp` (`src/esm/references/tyndp.py`) extracts the GB node's yearly outputs (generation by
   technology, capacities, full-load hours) into `data/derived/references/tyndp2024/`. The hourly sheet
   (prices, demand) and cross-border flows are next. Note that TYNDP NT 2030 is not CP30: UK00 has
   217 TWh of offshore wind in 2030. So without harmonisation, the comparison measures input
   differences as much as model differences. Compare our CP30 run with TYNDP only after mapping both to
   the same technology groups, and record the input gap in the deviation register first.
4. Freeze the reproduced state as a tag; extensions (marine, LDES, our expansion) branch from it.

### Phase 6. Tests on outputs alone (Tier C) and plan evaluation (§2d)

Plan evaluation:
- Build the held-out ensemble: weather years split into planning and test sets, P90/P95/P99 demand,
  N-1 outages, a fuel shock, and the replayed stress weeks from §2a.
- A re-dispatch harness: fix a plan's capacities, dispatch it over the ensemble, and score it with `risk.py`.
- Weather years: 2010–2025, run most disparate first (Decisions of 2026-12-20, item 5).
- Baseline plans: **CP30** as represented (after Phase 5) is the baseline; today plus committed projects
  and the cost-optimal plan are comparators. FES is not a baseline plan.
- Near-optimal exploration around the cost optimum, then the cost–stress frontier and the envelope test.

Tier C:

- **Resolution convergence**, keeping the two error sources apart: resource resolution (renewable sites)
  and network resolution (clustering) varied separately (Frysztacki et al. 2021).
- **Disaggregation feasibility**: dispatch a coarse expansion plan on the full ETYS network, and report load
  shed and curtailment (Frysztacki et al. 2023).
- **Robustness**: several weather years (cost spread), near-optimal (MGA) alternatives, cost sensitivities.
- **Temporal aggregation** against hourly, with chronology kept for storage. Typical periods that are not
  linked across the year cannot carry seasonal storage and keep a ~2% cost offset even at 365 days;
  linked (inter-period) states converge above ~12 typical days, design stable from 27 (Kotzur 2018 [V]).
  Importance subsampling (Hilbers 2019 [V]) scrambles time steps, so it applies only to expansion runs
  without storage or ramping; not to the LDES phase.

### Phase 7. Report and decision

- A validation report per model version:
  - the leakage matrix;
  - scorecards by family, tier and use;
  - skill against baselines;
  - the forcing and resolution ladders;
  - the deviation register;
  - known failure modes.
- A decision per use: fit for use, fit with caveats, or not fit. The recommended configuration
  becomes the base for capacity expansion (Step 1 of the project).

### Order and effort (rough)

Phases 0 and 1 run in parallel. Phase 2 is mostly built. Phase 3 is weekly windows at zonal (minutes to
hours each), then about 30 zonal full years. Phase 4 cost is bounded by the number of windows. Phase 5
cost is set by upstream's CP30 study: twelve monthly two-stage solves on the full ETYS network, days on
the HPC. Start with the Stage 1 family and the tutorial week. Phase 6 runs on the expansion setup, after
Phase 5.

---

## Decisions of 2026-12-20

1. **Price target: MID now, plus the N2EX day-ahead auction where it exists.** MID is open and
   half-hourly, so it is the target from now on. N2EX GB day-ahead prices are open on the NESO data
   portal (dataset `day-ahead-power-exchange-prices-nordpool`, resource
   `4f27eea5-7038-4f73-9740-e3e4ad47c26a`, NESO Open Data Licence; updated 2026-12-21):
   - The portal keeps a rolling five years: it starts at 2021-09-20 today, so there is no N2EX for 2019,
     2020 (the fit year) or most of 2021. N2EX is therefore a second target on the test windows from
     2021-09-20, never a fitting target; MID remains the only price target for fitting.
   - Older rows drop off as the window rolls, so the loader archives the full download now (raw, with
     manifest, as for ELEXON) and appends later.
   - Hourly, 46,033 rows for 1,920 days (47 hours missing). Clock-change days have 24 rows each, so the
     time base (UK local or UTC) must be established against MID before use.
   - EPEX GB day-ahead is treated as not publicly available until a source is found.
   The scoring code takes the target series as a parameter, so adding a target needs no other change. MID is a volume-weighted index of short-term trades, not an auction
   clearing price, so its spikes are noisier: score spikes with and without scarcity hours (§3, family C).
2. **No validation of the BM stage.** Validation covers wholesale + network only. A planning run will not
   have ELEXON bids, so BM results cannot be tested out of sample. Network results (boundary flows,
   congestion, curtailment) are still scored, from the network-constrained solve. Upstream's CP.18/CP.08
   balancing checks stay as upstream's, not as our acceptance tests.
3. **Years: 2019–2025.** Fit on 2020, test on 2021–2025 windows (`validation/periods.yaml`); 2019 is a
   training and buffer year.
4. **Stress definitions.** NESO's operational definitions first; statistical definitions beyond them.
   - **Operational (NESO, observed as events):** Capacity Market Notices (issued when the forecast margin
     is below the requirement plus 500 MW), Electricity Margin Notices, High Risk of Demand Reduction
     notices, demand control events, and Capacity Market System Stress Events (confirmed by NESO after a
     CMN). Source: BMRS system warnings and the CMN archive. In the model, the same rule is applied to
     the modelled margin (available capacity less demand and reserve requirement), so model and history
     use one definition. The reserve requirement is NESO's published operating reserve requirement, by
     season (decided 2026-12-21).
   - **Statistical (for signals beyond NESO's):** indicators from observed data only: wind and solar
     capacity factors, demand, residual demand, gas generation, MID (APX) price, saturation of the most
     congested boundary (flow / limit), nuclear availability, net imports, and pumped-storage state.
     Thresholds are empirical quantiles of the training years (P95 and P99, or P5/P1 for low-is-bad
     indicators), frozen in a committed file. Single indicators give single-hazard events; compound
     events are defined by joint exceedance (two or more indicators beyond their thresholds in the same
     hour), with the joint frequency compared against independence. Event extraction (duration, depth,
     merge gap) uses `risk.stress_events`. Optional, once the ensemble is long: peaks-over-threshold
     (generalised Pareto) fits for return levels. The out-of-distribution pipeline (§2a) is the same
     machinery on the same indicators.
5. **Weather years: 2010–2025, most disparate first.** (Revised 2026-12-20: years before 2010 are
   dropped, because they would need a weather-to-demand model, an extra artefact we do not want.)
   - Each weather year is paired with that year's observed demand shape (ESPENI/NESO), scaled to the
     plan's annual demand. No demand model is added.
   - Storage: 16 cutouts × 767 MB ≈ 12 GB. 2010–2024 are pre-built (Zenodo 18325225); 2025 is downloaded
     from the Copernicus CDS.
   - Order of runs: for each year, cheap features from the cutouts (annual and winter mean wind and solar
     capacity factor, heating degree days, the longest and the deepest wind-and-solar drought via
     `risk.stress_events`, the coldest 5-day mean temperature, the largest residual-demand peak for a
     fixed fleet); standardise; run first the year farthest from the centre, then the year farthest from
     those already run (farthest-point order), so the spread is covered early. With 16 years a full
     clustering adds little; k-medoids (k≈4) is the cross-check.
   - Literature priors to check: 2010 is the most expensive design year and 2020 the least robust
     (Gøtske et al. 2024 [V], 62 years, ±10% cost spread); winter wind droughts with cold drive unserved
     energy. A design from one year is biased: in a GB model with 36 years, 92% of single-year designs
     underbuilt peaking (median −20%) and overbuilt wind (+15%), and a random design year had a 50%
     chance of at least one hour of shortage in another year (Hilbers et al. 2019 [V]). Plans are
     therefore designed on several years, never one.
6. **The baseline plan is CP30.** It has concrete deliverables and is being implemented; FES pathways are
   kept as Tier B references only.

### What the literature read on 2026-12-20 changes

- **Forced flows fit better and prove less.** In a PyPSA-Eur backcast of 2018, fixing cross-border flows
  to observed values gave the closest generation match (deviation index 0.18 against 0.34 at 1,037 nodes
  and 0.39 at country level), with carrier errors up to ±40% (Unnewehr et al. 2022 [V]). This is the F0
  rung of the forcing ladder, and why F0 is reported as leaked.
- **Price distribution metrics are headline metrics**, not extras: P10–P90 range, std ratio, and the
  price–net-demand slope (EuroMod; Ward et al.). Added to family C.
- **Disaggregation is a pass/fail test, not a diagnostic**: 100–200 node models of Europe still shed
  3–7% of load when their plans are dispatched at full resolution, and curtailment differs 1–3% between
  disaggregation methods (Frysztacki et al. 2023 [V]). Phase 6 re-dispatch on ETYS reports both.
- **Clustering method**: Ward's hierarchical clustering on annual capacity factors, restricted to
  connected nodes, keeps the best sites at the lowest resolution (best wind site, 53.3% capacity factor,
  kept at 97 nodes, against 517 nodes for k-means; Frysztacki et al. 2022 [V]). Upstream's GSP clustering
  is spatial, not feature-based: add a feature-based rung to Phase 4 if GSP clustering fails Tier C.
- **Near-optimal space is wide**: a 0.5% cost slack already allows a large range of investments (Neumann
  & Brown 2021 [V]). Supports §2d's envelope test with small ε.
- **Losses matter for expansion**: ignoring losses overstates optimal grid expansion by 20% (Neumann et
  al. 2022 [V]). Keep losses on in expansion runs.

## Decisions of 2026-12-21

1. **Operational constraints earn their place only by fidelity.** Ramp limits and unit commitment are not
   needed for capacity expansion; they stay only if they make the simplified model behave more like the
   real system, above all at stress. Nothing is patched to make a test pass.
2. **Stage A, dispatch formulation** (`workflows/dispatch_stage_a.pbs`, scenarios `Dispatch_<year>_<arm>`
   in `esm-gb.yaml`). Stage 1 only (wholesale, copperplate, rolling day-ahead 24 h + 24 h look-ahead),
   Zonal, full years 2019 and 2020 for selection; 2021–2024 confirm once, with the choice frozen.
   - Arms: A0 LP without ramp limits (1 h, 3 h); A1 LP with upstream's ramp limits (1 h, 3 h);
     A2 linearised unit commitment with ramps (Hua et al. 2017 relaxation). A3 (MILP commitment,
     `milp_fixed`) runs only if A1/A2 show commitment matters; on PyPSA 1.2.4 it needs a fix in
     `wholesale_commitment.py` (PyPSA ≥1.1 ramp-limits the first snapshot of a unit that was off), which
     restores upstream's intent and is a version fix, not a fit.
   - Held equal across arms: marginal costs from fuel and carbon prices (no same-year empirical
     calibration, which fits observed MID and already contains start costs); scarcity pricing off (its
     curve is calibrated on 2024 N2EX, a test year); interconnector flows fixed to observed. Fixed flows
     flatter every arm's fit equally, so the comparison between arms stays fair; absolute fit is
     reported with that caveat.
   - Scored on all hours and on stress hours against ELEXON: gas ramps (P95/P99), gas output on low
     residual-demand days, coal on/off, pumped-storage cycling, price shape (daily spread, P10–P90,
     spikes, slope against net demand). The price-setting unit is identified in the model as the interior
     unit at the margin; for the real system it is inferred from which fleet moves at the margin (FUELHH)
     and from SRMC bands once daily fuel prices are in (Stage B).
   - Stress hours: NESO notices (CMN/EMN archive), training-year P95 residual demand, drought windows
     (`periods.yaml`).
   - Decision rule, fixed in advance: an arm is adopted if it improves the stress-hour scores in both
     selection years, with a block-bootstrap confidence interval excluding zero.
3. **Stage B, daily fuel prices** (`workflows/dispatch_stage_b.pbs`, `Dispatch_<year>_B1_ramp_dailygas_1h`),
   in parallel with Stage A. Gas: the daily System Average Price (ONS from National Gas Transmission, Open
   Government Licence, daily from 2018-01-01, `esm-fetch-ons`), fed through patch 0011. Upstream's annual
   gas table is above the observed mean in every year (2019: 20 vs 12.0 GBP/MWh_th; 2020: 12 vs 8.6;
   2021: 45 vs 39.0; 2022: 80 vs 71.2), and within-year swings are large (2021: 14–145). Carbon keeps the
   annual value: daily allowance prices are not open (ICE, EEX); UK ETS auction results (fortnightly, from
   May 2021) are a candidate. Coal and oil keep the annual value. Compared with A1, which differs only in
   the gas price. The gas price is an observed input, declared in `observed_inputs.yaml`; no scored
   metric measures it.
4. **CP30 without its tuning knobs** (`workflows/cp30_untuned.pbs`, study `esm_cp30`). The 2026-12-20 CP30
   Stage 1 run is priced mostly by storage (batteries 42% of hours at a mean of 73 GBP/MWh, CCGT 8% at
   117, consistent with CCGT SRMC), so its distance from CP.32 reflects the battery round trip (0.7) and
   storage floor (15 GBP/MWh) fitted to CP30, not gas costs. The untuned family drops those, the
   interconnector hurdle refit, the hydrogen offtake scale, the churn sink and scarcity pricing, and is
   judged on ES1 energy; its gap to CP30 is the honest measure.
5. **Day-ahead auction data is a target, not an input.** The auctions clear the day before delivery; the
   model's Stage 1 is the day-ahead market, so observed auction results would leak the target, and for
   future years there are none. EPEX and N2EX via Modo Energy (`esm-fetch-modo`) need a subscription that
   covers those endpoints; validation proceeds without them.

## Remaining open questions

- A source for EPEX GB day-ahead prices (item 1); until then it is treated as not public.
