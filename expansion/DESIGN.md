# Capacity expansion: design (draft 2, 2026-12-29)

Decisions of 2026-12-27 (user): post-build layer in esm-gb; horizons of years to decades, tested first on a
small horizon; 2030 (CP30) then 2035; greenfield options, planned together with the LDES and marine
enhancements; interconnectors from FES net imports first, foreign-price links as a sensitivity; CP30
clean-power share and carbon price, each alone and together; CP30 is an input and an intercomparison lens,
never a target; dispatch base is D1.

## 1. Architecture

```
upstream PyPSA-GB build (our scenario: CP30/FES targets, Zonal, full year, vanilla or calibrated settings)
   └─ resources/network/{scenario}.nc          finalised network, before any solve (rules/solve.smk)
        └─ esm-expand (src/esm/expansion/)     candidates, costs, constraints, periods  ← config/expansion/*.yaml
             └─ linopy + Gurobi                 one LP per period (myopic) or one multi-period LP (foresight)
                  └─ runs/<id>/expansion/       solved network + tidy capacities, costs, dispatch
                       └─ esm-score lenses      backtest / behavioural / intercomparison / plan
```

- The layer works on any PyPSA network that has buses, carriers and time series: it does not read
  upstream's config. This keeps it framework-agnostic: another GB model that writes a PyPSA network can
  go through the same layer.
- Vanilla vs calibrated arms are different upstream builds (different scenario templates), run through
  the same layer with the same expansion config. Only the build differs.
- Upstream's market machinery (rolling windows, BM stage) is not used inside expansion: the investment
  problem is one LP over the period's full chronology. Each expansion result is then re-dispatched through
  upstream's two-stage market for the behavioural and plan lenses (fix capacities, run D1 + network).

## 2. What can be built

| Component | Brownfield | Greenfield | Notes |
|---|---|---|---|
| Offshore wind | CP30/FES fleet and pipeline as floor | per-zone candidates up to leasing potential | profiles from upstream's atlite cutouts; Crown Estate rounds for potential |
| Onshore wind, solar | floor as above | per-zone candidates up to land potential | FES regional breakdown (data/network/ETYS/fes2024_regional_breakdown_gsp_info.csv) for siting |
| Gas (CCGT, OCGT), hydrogen-ready peakers | existing as floor, retirements by age | candidates per zone | CCS variants later |
| Nuclear, biomass/BECCS | fixed at pathway values | none at first | lead times exceed the horizon steps |
| Batteries | existing as floor | Store + Link, power and energy sized apart | 1-8 h emerges from costs |
| LDES | none | Store + Link with technology-specific costs (pumped hydro sites, compressed/liquid air, iron-air, hydrogen) | enhancement 4; candidate list from the user's compilation |
| Marine | pipeline (tidal stream, wave) | per-site candidates: tidal stream, wave, tidal lagoon/range | enhancement 3; upstream has generate_marine_profiles.py |
| Zonal boundaries (B6, B4, B7a, ...) | 2030 capability as floor | extendable per MW at NOA/ETYS project costs | the regime archetype lives here |
| Interconnectors | FES capacity per pathway and year | fixed in the base case | extendable is a later sensitivity |

Greenfield candidates are generic, one per zone and technology, with a zone-mean capacity-factor profile
and a potential cap. They are added by the layer, not by upstream.

## 3. Constraints

- Floors: existing plus committed capacity (CfD rounds, CP30 pipeline) as p_nom_min; retirements by
  declared closure dates.
- Potentials: per zone and technology (p_nom_max).
- Policy (three arms): (a) CP30 clean-power share: unabated gas at most 5% of generation, as CP30 defines
  it; (b) carbon price (UK ETS plus carbon price support, pathway trajectory); (c) both together.
  For 2035 onwards, a CO2 cap from the carbon budgets replaces (a) in the cap arm.
- Security: de-rated margin above ACS peak demand, with Capacity Market de-rating factors
  (upstream data/market, data/LOLE). Interconnectors count at their CM de-rating factor.
- Build rates: GW per year per technology, for multi-period runs.
- Demand and flexibility: from the pathway through upstream's demand modules (EVs, heat pumps,
  electrolysis, CP30 flexibility).

## 4. Interconnectors: the two options

**What FES provides.** FES 2025 ES1 gives, per pathway and year, interconnector capacity (MW) and annual
import and export energy (TWh). Nothing hourly. A "FES net-import profile" therefore has to be built.

**Option F (base case): fixed hourly flows scaled to FES annual totals.**
- Build: take an hourly flow shape, scale imports and exports separately to the FES annual TWh, clip at the
  FES capacity, and fix the links (p_set). About a day of work in the layer.
- Shape source: either the historical flows of the weather year (ESPENI, available 2010-2025), or the
  flows of a price-based run (option P) rescaled to FES totals.
- Weakness: flows cannot respond to GB scarcity or surplus. Historical shapes come from a system that
  imported most of the time; in 2030 GB exports in windy hours. That fixed flow is itself a rigidity
  archetype, which is worth measuring rather than hiding.

**Option P (sensitivity): links against exogenous foreign prices.**
- Already built upstream: future scenarios add one priced supply generator per foreign market behind the
  trade links. Price sources are "derived" (annual mean from the FES European generation mix in ES2, with
  an hourly ENTSO-E shape), "entsoe", "cp30" (CP.29 import/export prices, or TYNDP 2030 rebased) or a csv;
  low/central/high cases; cable outages. The layer inherits it from the build at no cost.
- Weakness: consistency of weather. Foreign prices must come from the same weather as GB's wind and
  demand; a North Sea wind lull hits GB and its neighbours together. ENTSO-E price shapes exist only for
  2015 onwards, so weather years 2010-2014 would pair GB weather with another year's prices. TYNDP hourly
  prices are tied to TYNDP climate years and keep that consistency for those years only.
- Weakness: in expansion, cheap imports in tight hours displace GB firm capacity unless foreign scarcity
  prices are right. The security constraint (interconnectors at CM de-rating) bounds this.
- Complexity: low to build, higher to make credible. The work is in choosing and checking the price
  series, not in code.

**Option F+P (hybrid, later):** price-based links plus annual import and export energy constraints at the
FES totals. Flows respond hourly, totals follow FES.

The Option F against Option P difference is a direct test of the rigidity archetype at the GB border.

## 5. Horizons

- E1 test horizon: 2030 only, one weather year, one period. Then a short multi-period test
  (2030 → 2035) to exercise build years, lifetimes and retirements.
- Myopic: one period at a time, capacities carried forward. Perfect foresight: PyPSA multi-investment
  periods (build_year, lifetime, discounting) in one LP.
- Target: 2030 → 2050 in 5-year steps, several weather years per period.
- Weather: 2010-2025 split into planning years and held-out test years (plan lens). For tractability,
  plan on a few years chosen to span the distribution (most disparate first), and test on the rest.

## 6. Experiments (mapped to archetypes)

1. Vanilla vs calibrated, then one correction at a time (MEL-style availability, wind factors and
   embedded accounting, boundary representation, hydro flexibility). Each shift is compared with the
   spread across weather years. Propagation = relative change in expansion output / relative change
   in the dispatch metric, read as damped, neutral or amplified.
2. Resolution: time-step ladder inside expansion; full chronology vs representative days.
3. Regime (B6): myopic vs perfect foresight; B6 capability paths from successive ETYS editions; a
   stress case at the 2024 limits (about 2.6 GW).
4. Rigidity: hydro flexible vs rigid; interconnectors F vs P.
5. Policy: clean-power share, carbon price, both.
6. System types (case dependence): FES Falling Behind (dispatchable-heavy), Holistic Transition and
   Electric Engagement (storage and flexibility heavy), Hydrogen Evolution (strong seasonal fingerprint);
   CP30 FFR and New Dispatch for 2030.

## 7. Phases

- E0: our scenarios that build CP30 FFR 2030 and FES 2035 on Zonal for a full year (vanilla and
  calibrated templates); the pre-solve network collected from the HPC; layer skeleton (esm-expand):
  candidates, costs, floors, potentials, solve, tidy outputs. Dry runs locally, solves on the HPC.
- E1: copperplate, 2030, one weather year, carbon-price arm, Option F. Functional check; CP30
  intercomparison table.
- E2: zonal with extendable boundaries; all three policy arms.
- E3: vanilla vs calibrated and single corrections; weather years. Core result for April.
- E4: multi-period 2030 → 2050, myopic vs foresight; resolution ladder; Option P; LDES and marine
  candidates.

## 8. Sources and status (2026-12-29)

**Code:** src/esm/expansion/ (esm-expand): build.py (periods, candidates, boundary capability, boundary
vintages), policy.py (carbon price, clean-power share, CO2 cap, capacity margin, potentials, charger ties),
costs.py, sources.py (builds costs.csv), __main__.py (CLI). Perfect foresight first (PyPSA multi-investment
periods); myopic later. Tests: tests/test_expansion.py (tiny solve with HiGHS where PyPSA is installed).
Runs in models/pypsa-gb/.venv (PYTHONPATH=src). Config: expansion/e1_cp30_2030.yaml.

**Builds:** Expansion_2030_CP30FFR_{vanilla,calibrated}, Expansion_2035_FESHT_{vanilla,calibrated}
(esm-gb.yaml; workflows/expansion_build.pbs). Both dry-run cleanly (37 and 31 jobs).

**Generation costs:** DESNZ Electricity Generation Costs 2023, Annex A, medium case (real 2021), first;
PyPSA technology-data v0.16.0 for storage, nuclear and LDES placeholders, each row naming technology-data's
original source; ONS CPI D7BT for restatement; ECB EUR/GBP for EUR rows. DESNZ 2025 edition exists
(January 2026): the user chose 2023. costs_comparison.csv flags >30% gaps: technology-data is 27-33% below
DESNZ for onshore wind and OCGT, ~23-26% below for offshore wind, ~20% above for CCGT.

**Transmission costs:** the user's order was NAO, then ETYS. Checked: NAO (HC 589, Sep 2026) audits value
for money and reports Ofgem's and NESO's figures (programme totals; EGL1/EGL2 only, price base unstated);
it estimates no project costs. ETYS gives capabilities, not costs. NESO's Beyond 2030 publishes no option
costs (bands only). The granular primary source is Ofgem's ASTI Project Assessment decisions (line-item
allowances with MW and km), which NAO repeats. expansion/boundary_costs.csv uses Ofgem PA figures,
cross-checked against NAO (agree once price bases match).

**Boundary capability:** upstream's zonal links are round placeholders (B6 = 22 GW). The layer resets the
existing B6 links to ETYS capability (upstream data/network/etys2024_cp30_boundary_capability.csv: B6
10.2 GW in 2030, 19.3 GW in 2035 under HT/EE). Calibration transfer = derate (observed operational limit /
ETYS capability over the backtest years); 1.0 in the vanilla arm.

**Potentials (built 2026-12-29, expansion/potentials.csv, esm.expansion.potentials):** PyPSA-Eur land
eligibility (its default settings, checked against open-TYNDP, which sets no potentials of its own), with
JNCC SAC + SPA + marine SAC boundaries for protected sites (user's choice over the Natura 2000 raster).
Offshore regions = British EEZ split into Voronoi cells of the zonal buses (PyPSA-Eur method).
GB totals: onshore wind 412 GW, solar 800 GW, fixed offshore 72 GW (182 GW without protected sites),
floating 598 GW (658 GW).
- Onshore and solar are generous. Onshore eligible area is ~137,000 km2 (412 GW at 3 MW/km2), 1.7x McKenna
  et al. 2022's technical area for GB onshore wind (81,000 km2, 1,324 TWh, Table 4). Their scenicness
  quartile scenarios cut it to 35,000 / 22,000 / 11,000 km2 (962 / 586 / 267 TWh). The 215-479 TWh often
  quoted is the Vivid Economics study for the CCC, which McKenna cite as conservative. The strict bound for
  later: McKenna scenario 3 or 4 (scenicness <= 4.67 or <= 3.67, Scenic-Or-Not ratings).
- Offshore: Lavidas et al. 2025 (PyPSA-Eur-MREL) find the climate data's resolution, not the eligibility
  rules, drives offshore and coastal build: ERA5 (31 km) under-estimates near-shore output, CERRA (5.5 km)
  changes installed wind by ~50%. In this layer that is the candidate profile (DECISIONS #58), a separate
  rung from the network ladder.
- Offshore with protected sites is below CP30 FFR 2030 capacity in five zones (e.g. Z12 East Anglia 2.7 vs
  9.0 GW; Z10 8.4 vs 11.3 GW): the Southern North Sea and Dogger Bank SACs hold consented farms. Default for
  E1: offshore without the protected-site layer (potentials_column); with it as a sensitivity.
- Floating is dominated by deep water west of Shetland and the Hebrides (Z1_1 184 GW, Z1_2 119 GW).
- Existing 2020 capacity is inside every zone's potential. Where existing exceeds a potential, the layer
  allows no new capacity there (no infeasibility).
- Wind paper (Wang et al. 2025, arXiv 2511.04781) is a bias correction for the wind fix, not potentials.

**Placeholders to source before E1 results:** carbon price trajectory; carbon price already embedded in
the build's marginal costs; capacity margin and Capacity Market de-rating factors; zonal potentials;
LDES and marine candidates (user's compilation); B6 derate from the backtest.

## 9. Open items

- Onshore potentials stricter than PyPSA-Eur defaults (e.g. McKenna 2022 CCC-based constraints) as a sensitivity.
- LDES and marine candidate lists and costs: from the user's compilation.
- Onshore AC reinforcement cost per MW-km (an Ofgem PA with a boundary MW uplift).
- B4 and other boundaries in boundary_capability (links shared with B6 need a joint scaling).
- Per-period demand and fleet from each period's own build (2035 from the FES 2035 build), instead of
  demand_scale.
