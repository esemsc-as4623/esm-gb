| # | Area | Decision | Alternatives |
|---|---|---|---|
| 1 | Framework | Extend PyPSA-GB (v2.3.0, pinned 4f101596) through patches and an overlay, no fork | Fork PyPSA-GB; PyPSA-Eur GB subset; open-TYNDP; own model from scratch; another framework (GenX, TIMES, Calliope, PLEXOS, Backbone, SpineOpt); several frameworks side by side |
| 2 | Framework | PyPSA 1.2.4 | PyPSA 1.0.7 (failed validation); latest PyPSA release; upstream's pinned version unpatched |
| 3 | Solver | Gurobi (WLS) | HiGHS; CPLEX; Xpress; COPT; MOSEK; open solvers for reproducibility, Gurobi for speed |
| 4 | Execution | Every solve on the HPC through workflows/*.pbs | Local solves; cloud; snakemake cluster profile; mixed (small local, large HPC) |
| 5 | Validation design | Fitted inputs, fit year 2020, test years 2021-25 | Inputs pinned to observations; fit 2019; fit several years; leave-one-year-out cross-validation; rolling-origin; no fitting (vanilla only) |
| 6 | Validation design | Factorial release of corrections, one at a time, each must earn its place | All corrections at once; greedy forward selection; backward elimination; full factorial; Bayesian model averaging |
| 7 | Validation terminology | Oberkampf & Roy V&V terms (verification, validation, calibration, prediction) | ASME V&V 10/20; IPCC model evaluation terms; ML train/validation/test terms; ESM community terms (backcasting, ex-post) |
| 8 | Lenses | Backtest, behavioural, intercomparison and plan lenses, every applicable lens on every run | Backtest only; intercomparison only (reproduce a study); plan-adequacy only; a single composite score |
| 9 | CP30 role | Input and intercomparison lens, never a target | Calibration target (upstream's tuned path); benchmark to reproduce; ignore CP30 |
| 10 | Spatial resolution | Zonal network (20 GB zones) | Copperplate; NESO boundary-reduced (B-zones); ETYS full (~2,400 buses); clustered ETYS (n = 50, 100, 200); GSP level |
| 11 | Network topology | 2019-2021 topology (Western HVDC in, Eastern out), patch 0012 | Upstream's current topology; year-specific topology per solve year; ETYS future topology |
| 12 | Boundaries | B6 and SSE-SP as aggregate constraints at the solve year's quarterly-median NESO limits (declared fitted) | Static ETYS capability; monthly medians; daily or hourly observed limits; upstream link ratings; no boundary constraints; more boundaries (B4, B7, B8, EC5) |
| 13 | Temporal resolution | Full year at 1 h | 30 min; 2 h, 3 h, 6 h; representative days or weeks; tsam clustering; segmentation; esm-periods selection |
| 14 | Market structure | Two stages: day-ahead copperplate, then balancing mechanism on zonal | Single nodal dispatch; single zonal dispatch; three stages (day-ahead, intraday, BM); stochastic two-stage |
| 15 | Foresight in dispatch | Rolling 24 h windows | Full-year perfect foresight; 48 h with overlap; 7-day windows; myopic hourly |
| 16 | Formulation | D1 plain LP, no ramps, no unit commitment | D2 ramp limits (over-damps; rejected); linearised UC (LUC); clustered integer UC; full MILP UC; min stable generation only; start-up costs only |
| 17 | Balancing scope | Embedded generation held at day-ahead; units below 1 MW excluded | Embedded redispatchable; all units redispatchable; BM-registered units only |
| 18 | Fuel prices | Upstream fuel and carbon tables with daily ONS SAP gas | Monthly gas; day-ahead NBP; forward curves; fitted gas price; ENTSO-E or Ember prices |
| 19 | Efficiencies | JRC per-unit efficiencies | Upstream carrier-level efficiencies; DUKES fleet averages; fitted per unit; heat-rate curves |
| 20 | Nuclear cost | Marginal cost GBP 10/MWh | Fuel-only cost; zero; fitted; must-run constraint |
| 21 | Subsidies | ROC support on | Off; CfD strike prices as negative bids; full subsidy stack |
| 22 | Price calibration | MID calibration off; scarcity pricing off | MID calibration on; scarcity adder; ORDC; VoLL-based pricing |
| 23 | Thermal availability | MEL monthly caps | No caps; REMIT outages; seasonal derates; hourly MEL; forced outage rates |
| 24 | Interconnectors (dispatch) | Flows fixed to observed | Exogenous foreign prices; FES-scaled profiles; full European model; hybrid fixed plus price |
| 25 | Renewables (dispatch) | Performance factors 0.646 / 0.805 / 0.894 | Upstream validation_2020 factors (W1); embedded accounting fix (W2); factors by nation and type (W3); bias-corrected reanalysis (Wang et al. 2025); CERRA or other high-resolution reanalysis; no factors |
| 26 | Embedded generation | ESPENI embedded series | NESO embedded estimates; PV_Live for solar; modelled REPD output; residual of ESPENI minus REPD |
| 27 | REPD overlap | Exclusion of REPD onshore ≤ 10 MW on in network study, off in dispatch study (to harmonise) | On everywhere; off everywhere; different size threshold |
| 28 | Hydro | Reservoir with water budget | Run-of-river profile; fixed observed output; pumped-storage-style storage; inflow model |
| 29 | Weather years | Solve year's own weather for history; 2013 for future builds | Multiple weather years; extreme years; climate-adjusted years; full 1985-2024 sweep |
| 30 | Data versioning | One ELEXON version folder (2026-12-17) | Latest at each run; several versions kept |
| 31 | Leakage control | Fit/test year split with checks in code | Blind hold-out managed by a third party; pre-registration; time-forward only |
| 32 | Expansion architecture | Post-build layer (esm-expand) over upstream's unsolved network | Expansion inside upstream snakemake; PyPSA-Eur's prepare/solve chain; separate expansion model |
| 33 | Expansion foresight | Perfect foresight over periods | Myopic; rolling horizon; stochastic; robust; MGA near-optimal spaces |
| 34 | Expansion horizon | 2030 and 2035 | Single year 2030; 2030-2050 in 5-year steps; to 2050 in decades; 2035 alone |
| 35 | Expansion base fleet | CP30 FFR 2030 (and FES 2025 HT 2035) | FES other pathways (Electric Engagement, Hydrogen Evolution, Falling Behind, Ten Year Forecast); CP30 New Dispatch; DUKES today; greenfield everything |
| 36 | Brownfield vs greenfield | Brownfield fleet plus greenfield candidates in every zone | Greenfield only; brownfield only with fixed sites; candidate sites from REPD pipeline |
| 37 | Vanilla vs calibrated | Vanilla (upstream defaults) and calibrated (JRC efficiencies plus transferred factors) arms | Calibrated only; vanilla only; one arm per correction |
| 38 | Calibration transfer | Derates and boundary utilisation carried to future runs | No transfer; transfer every historical correction directly; learned mapping (ML) from history to future |
| 39 | Generation costs | DESNZ Electricity Generation Costs 2023, medium case | DESNZ 2025 edition; DESNZ low or high case; PyPSA technology-data throughout; NREL ATB; IEA WEO; Lazard; CCC; BEIS 2020; learning curves |
| 40 | Cost gaps | PyPSA technology-data v0.16.0, traced to original sources | Danish Energy Agency direct; NREL ATB; PNNL storage cost report; Viswanathan 2022 direct; user's LDES compilation |
| 41 | Price base | 2024 prices, ONS CPI | GDP deflator (DESNZ's choice); 2021 prices; nominal |
| 42 | Currency conversion | ECB annual average EUR/GBP of the currency year | PPP rates; fixed rate; conversion in the price year |
| 43 | Discount rate | 3.5% real (Green Book) | Technology-specific hurdle rates (DESNZ); WACC by technology; 7%; 0% |
| 44 | Transmission costs | Ofgem ASTI Project Assessment decisions (EGL1, EGL2), cross-checked against NAO | NAO totals; ETYS/NOA option costs; NESO Beyond 2030 cost bands; TYNDP project costs; PyPSA-Eur line costs; per-km literature values |
| 45 | Default reinforcement cost | GBP 5,384/MW/km (mean of EGL1 and EGL2), route factor 1.2, for all links | Separate onshore AC cost; EGL1 or EGL2 alone; per-boundary costs; capacity-dependent costs |
| 46 | Existing boundary ratings | B6 reset to ETYS capability (HT) times derate | Upstream placeholder ratings (22 GW); observed operational limits; ETYS other pathways; all boundaries from ETYS |
| 47 | Interconnectors (expansion) | Exogenous foreign prices (upstream default) | FES-scaled hourly flows; hybrid; endogenous European model; fixed net import |
| 48 | Interconnector expansion | Not extendable | Extendable with project costs; NESO cap-and-floor pipeline only |
| 49 | Potentials method | PyPSA-Eur land eligibility with its default settings | open-TYNDP (no potentials; capacities fixed to PEMMDB); TYNDP 2024 trajectories and offshore hub zone potentials; McKenna et al. 2022 scenicness scenarios (81,000 / 35,000 / 22,000 / 11,000 km² onshore); Vivid Economics for the CCC (215-479 TWh); Crown Estate leasing areas; Oxford Smith School; FES regional ceilings |
| 50 | Protected sites | JNCC SAC + SPA + marine SAC boundaries | EEA Natura 2000 raster; add Ramsar; add MPAs (MCZs, NCMPAs); add SSSIs and national parks; AONBs; none |
| 51 | Offshore protected sites | Offshore without the protected-site layer (E1 default) | Strict PyPSA-Eur (protected sites excluded); exclude only seabed-habitat sites; partial density inside sites |
| 52 | Onshore bound | PyPSA-Eur defaults for now; strict McKenna-based bound later | McKenna scenario 3 or 4 (scenicness ≤ 4.67 or ≤ 3.67); Vivid Economics / CCC; planning-policy-based (England onshore restrictions); FES regional ceiling; social acceptance distance rules |
| 53 | Capacity densities | Onshore 3, offshore 2, solar 5.1 MW/km² | Scholz 2012 values; McKenna 2022 densities; Bosch 2018; GB-specific densities; turbine spacing rules |
| 54 | Land cover data | CORINE 2006 (PyPSA-Eur archive, 250 m) | CORINE 2018; UKCEH Land Cover Map; LUISA; OS MasterMap |
| 55 | Bathymetry | GEBCO 2014 | GEBCO 2024; EMODnet bathymetry; Admiralty data |
| 56 | Offshore regions | British EEZ split by Voronoi cells of zonal buses | Assign to connection zone; Crown Estate leasing zones; TYNDP offshore nodes; nearest coast; separate offshore buses |
| 57 | Floating offshore | Candidate at DESNZ floating costs, fixed-bottom profile as proxy | Own floating profile; exclude floating; cap floating by depth band or distance |
| 58 | Renewable profiles for candidates | Capacity-weighted existing profile per zone, national mean where none exists | atlite profiles per zone from the 2013 cutout; PECD; CERRA-based profiles (Lavidas et al. 2025); ECHOWAVE for wave; best-site profiles; resource classes |
| 59 | Candidate technologies | Onshore and offshore wind (fixed, floating), solar, OCGT, hydrogen CCGT, battery, LAES, ACAES, boundary reinforcements | Add nuclear, CCS gas, BECCS, tidal stream, wave, pumped hydro, hydrogen storage, iron-air, DSR, electrolysis; remove hydrogen CCGT |
| 60 | Thermal candidate fuel cost | Taken from the build's own marginal costs | Cost table fuel prices; FES fuel price assumptions; carbon-inclusive DESNZ prices |
| 61 | Storage representation | Power and energy sized separately (store plus charger and discharger links) | Fixed duration StorageUnit; duration bands; several technologies per zone |
| 62 | Policy constraints | Carbon price, clean-power share, and both together | CO2 cap; emissions intensity limit; renewable share; no policy constraint; carbon budget over periods |
| 63 | Carbon price | Placeholder GBP 120 (2030), 150 (2035) | DESNZ carbon values; UK ETS projections; CCC; FES carbon prices; shadow price from a cap |
| 64 | Clean-power share | At most 5% unabated gas (CP30) | 1% or 10%; hourly clean share; annual zero-carbon target |
| 65 | Adequacy | De-rated capacity margin (placeholder factors) | Capacity Market de-rating factors; LOLE constraint; stochastic adequacy; none |
| 66 | Demand for 2035 period | Same as 2030 for the pipeline test (demand_scale empty) | FES 2035 build's demand; scaled by FES totals; separate network per period |
| 67 | Retirements | None between periods yet | FES closure dates; DUKES planned closures; lifetime-based |
| 68 | First run | Pipeline test: 48 h, one arm, then full year | Full year at once; reduced snapshots via clustering; one month |
