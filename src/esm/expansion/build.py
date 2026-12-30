"""Turn a built (dispatch-only) PyPSA network into a perfect-foresight multi-period expansion problem.

Every addition is a new component with its own build year, so later investments pay only from the period
they are built in: greenfield generators and storage per zone, and parallel 'ext' vintages of the
inter-zone links. Existing assets are kept as they are, active from the first period, and retire at their
closure year if one is given (config 'retirements').
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import costs as C


def discount_weights(periods: list[int], rate: float, base: int | None = None) -> pd.DataFrame:
    """PyPSA investment_period_weightings: 'years' each period stands for, and the discounted 'objective'."""
    base = periods[0] if base is None else base
    ends = periods[1:] + [periods[-1] + (periods[-1] - periods[-2] if len(periods) > 1 else 1)]
    years = [e - p for p, e in zip(periods, ends)]
    obj = [sum((1 + rate) ** -(y - base) for y in range(p, p + n)) for p, n in zip(periods, years)]
    return pd.DataFrame({"years": years, "objective": obj}, index=pd.Index(periods, name="period"))


def set_periods(n, periods: list[int], rate: float, demand_scale: dict | None = None):
    """Repeat the network's one-year chronology for each period, weight periods, scale demand per period."""
    n.set_investment_periods(periods)
    w = discount_weights(periods, rate)
    n.investment_period_weightings["years"] = w.years
    n.investment_period_weightings["objective"] = w.objective
    for p, f in (demand_scale or {}).items():
        if f != 1 and not n.loads_t.p_set.empty:
            n.loads_t.p_set.loc[int(p)] *= f
    for c in ("Generator", "StorageUnit", "Link", "Line", "Store"):
        df = n.static(c)
        if len(df):
            df.loc[df.build_year.eq(0), "build_year"] = periods[0]


def retire(n, retirements: pd.DataFrame | None, periods: list[int]):
    """retirements: component, name, closure_year. The asset is active for periods before closure_year."""
    if retirements is None or retirements.empty:
        return
    for r in retirements.itertuples():
        df = n.static(r.component)
        if r.name in df.index:
            df.loc[r.name, "lifetime"] = max(r.closure_year - df.loc[r.name, "build_year"], 0)


def gb_zones(n, cfg: dict) -> list[str]:
    """GB buses that can host candidates: zone carriers (AC), country GB where the network records it, and
    never the external interconnector buses."""
    b = n.buses[n.buses.carrier.isin(cfg.get("zone_carriers", ["AC"]))]
    if "country" in b:
        b = b[b.country.fillna("GB").eq("GB")]
    return list(b.index[~b.index.str.startswith("HVDC_External")])


def zone_profile(n, carriers: list[str]) -> dict[str, pd.Series]:
    """Capacity-weighted mean p_max_pu of existing generators of these carriers, per bus; national mean as
    'GB' for buses without any (greenfield in a zone with no existing plant of that kind)."""
    g = n.generators[n.generators.carrier.isin(carriers) & (n.generators.p_nom > 0)]
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")[g.index]
    out = {}
    for bus, gg in g.groupby("bus"):
        out[bus] = (pu[gg.index] * gg.p_nom).sum(axis=1) / gg.p_nom.sum()
    if len(g):
        out["GB"] = (pu * g.p_nom).sum(axis=1) / g.p_nom.sum()
    return out


def add_generator_candidates(n, cfg: dict, table: pd.DataFrame, periods: list[int], rate: float,
                             potentials: pd.DataFrame | None, log: list):
    """One extendable generator per zone, technology and period, added in one batch per technology and period.
    cfg['generators']: {technology: {carrier: model carrier, profile_from: [carriers], zones: all | [..],
    marginal_cost_from: [carriers]}}."""
    zones = gb_zones(n, cfg)
    for tech, spec in cfg.get("generators", {}).items():
        prof = zone_profile(n, spec.get("profile_from", [])) if spec.get("profile_from") else {}
        mc_build = _build_marginal_cost(n, spec["marginal_cost_from"], log, tech) if spec.get(
            "marginal_cost_from") else None
        zs = zones if spec.get("zones", "all") == "all" else spec["zones"]
        if potentials is not None and spec["carrier"] in set(potentials.carrier):
            have = set(potentials.loc[potentials.carrier == spec["carrier"], "bus"])
            dropped = [z for z in zs if z not in have]
            zs = [z for z in zs if z in have]
            if dropped:
                log.append(f"{tech}: no potential region at {', '.join(dropped)}; no candidate there")
        if spec.get("profile_from"):
            if "GB" not in prof:
                log.append(f"{tech}: no profile source anywhere; skipped")
                continue
            missing = [z for z in zs if z not in prof]
            if missing:
                log.append(f"{tech}: national mean profile at {len(missing)} of {len(zs)} buses without existing plant"
                           f" ({', '.join(missing[:8])}{' …' if len(missing) > 8 else ''})")
        for p in periods:
            names = [f"{z} {tech} {p}" for z in zs]
            eff = C.value(table, tech, "efficiency", p, 1.0) or 1.0
            mc = (mc_build / eff + C.value(table, tech, "vom", p, 0.0)) if mc_build is not None \
                else C.marginal_cost(table, tech, p)
            kw = {}
            if spec.get("profile_from"):
                cols = {}
                for z, name in zip(zs, names):
                    sv = prof.get(z, prof["GB"]).values
                    cols[name] = sv if len(sv) == len(n.snapshots) else np.tile(sv, len(periods))
                kw["p_max_pu"] = pd.DataFrame(cols, index=n.snapshots)
            n.add("Generator", names, bus=zs, carrier=spec["carrier"], p_nom_extendable=True, build_year=p,
                  lifetime=C.value(table, tech, "lifetime", p), capital_cost=C.capital_cost(table, tech, p, rate),
                  marginal_cost=mc, efficiency=eff, **kw)
    if potentials is not None:
        n.meta["esm_potentials"] = potentials.to_dict("records")


def _build_marginal_cost(n, carriers: list[str], log: list, tech: str) -> float | None:
    """Fuel and carbon cost per MWh of fuel, from the build: capacity-weighted time-mean of marginal cost x
    efficiency over existing generators of these carriers (their VOM is folded in, a small overstatement).
    The candidate divides it by its own efficiency. Keeps fuel and carbon prices from one source, the build."""
    g = n.generators[n.generators.carrier.isin(carriers) & (n.generators.p_nom > 0)]
    if g.empty:
        log.append(f"{tech}: no existing {carriers} to take fuel cost from; cost table used")
        return None
    mc = n.get_switchable_as_dense("Generator", "marginal_cost")[g.index].mean() * g.efficiency.clip(lower=0.05)
    return float((mc * g.p_nom).sum() / g.p_nom.sum())


def add_storage_candidates(n, cfg: dict, table: pd.DataFrame, periods: list[int], rate: float):
    """Power and energy sized apart: a Store on its own bus, a charger and a discharger Link (batched).
    cfg['storage']: {technology: {zones: all|[..], round_trip: share (else efficiency from the table)}}."""
    zones = gb_zones(n, cfg)
    for tech, spec in cfg.get("storage", {}).items():
        zs = zones if spec.get("zones", "all") == "all" else spec["zones"]
        for p in periods:
            b = [f"{z} {tech} {p}" for z in zs]
            rte = spec.get("round_trip", C.value(table, tech, "efficiency", p, 0.85))
            life = C.value(table, tech, "lifetime", p)
            life_e = C.value(table, tech, "lifetime_energy", p, life)
            n.add("Bus", b, carrier=tech)
            n.add("Store", b, bus=b, carrier=tech, e_nom_extendable=True, e_cyclic=True, build_year=p,
                  lifetime=life_e, capital_cost=C.energy_capital_cost(table, tech, p, rate))
            n.add("Link", [x + " charger" for x in b], bus0=zs, bus1=b, carrier=f"{tech} charger",
                  p_nom_extendable=True, efficiency=rte ** 0.5, build_year=p, lifetime=life, capital_cost=0.0)
            n.add("Link", [x + " discharger" for x in b], bus0=b, bus1=zs, carrier=f"{tech} discharger",
                  p_nom_extendable=True, efficiency=rte ** 0.5, build_year=p, lifetime=life,
                  capital_cost=C.capital_cost(table, tech, p, rate), marginal_cost=C.value(table, tech, "vom", p, 0.0))


def set_boundary_capability(n, spec: dict, table: pd.DataFrame, year: int, log: list):
    """Scale the existing links that cross each boundary so their summed rating equals the boundary's capability
    in `year` (ETYS) x derate. spec: {pathway, derate: {boundary: share}, links: {boundary: [link, ...]}}.
    derate is the calibration transfer: observed operational limit / ETYS capability in the backtest years
    (1.0 = take ETYS at face value, the vanilla arm)."""
    t = table[(table.fes_pathway == spec["pathway"]) & (table.year == year)].set_index("boundary").capability_mw
    for b, links in spec.get("links", {}).items():
        links = [l for l in links if l in n.links.index]
        if b not in t.index or not links:
            log.append(f"boundary {b}: no capability for {spec['pathway']} {year} or no links; left as built")
            continue
        target = t[b] * spec.get("derate", {}).get(b, 1.0)
        now = n.links.loc[links, "p_nom"].sum()
        n.links.loc[links, "p_nom"] *= target / now
        log.append(f"boundary {b}: {now:.0f} MW as built -> {target:.0f} MW (ETYS {t[b]:.0f} x derate)")


def add_boundary_candidates(n, cfg: dict, boundary_costs: pd.DataFrame | None, periods: list[int], rate: float,
                            log: list):
    """A parallel extendable vintage of every inter-zone link per period. Cost per MW: the link's row in
    boundary_costs (link, gbp_per_mw, lifetime, source), else default_gbp_per_mw_km x length."""
    spec = cfg.get("boundaries", {})
    if not spec.get("extendable", False):
        return
    carriers = spec.get("link_carriers")
    gb = gb_zones(n, cfg)
    links = n.links[(n.links.carrier.isin(carriers) if carriers else True)
                    & n.links.bus0.isin(gb) & n.links.bus1.isin(gb) & ~n.links.index.str.startswith("IC_")]
    bc = boundary_costs.set_index("link") if boundary_costs is not None and len(boundary_costs) else None
    life = spec.get("lifetime", 40)
    for name, l in links.iterrows():
        if bc is not None and name in bc.index:
            per_mw, life_l = bc.loc[name, "gbp_per_mw"], bc.loc[name].get("lifetime", life)
        else:
            km = _length_km(n, l.bus0, l.bus1) * spec.get("route_factor", 1.2)
            per_mw, life_l = spec["default_gbp_per_mw_km"] * km, life
            log.append(f"boundary {name}: default cost, {km:.0f} km")
        for p in periods:
            n.add("Link", f"{name} ext {p}", bus0=l.bus0, bus1=l.bus1, carrier=l.carrier, p_nom_extendable=True,
                  p_min_pu=l.p_min_pu, efficiency=l.efficiency, build_year=p, lifetime=life_l,
                  capital_cost=per_mw * C.annuity(rate, life_l))


def _length_km(n, a: str, b: str) -> float:
    x, y = n.buses.loc[[a, b], "x"].values, n.buses.loc[[a, b], "y"].values
    if np.abs(x).max() > 1e3:                       # projected metres (OSGB)
        return float(np.hypot(*(np.diff(x), np.diff(y)))[0] / 1e3)
    k = np.cos(np.radians(y.mean()))                # lon/lat degrees
    return float(np.hypot(np.diff(x) * k, np.diff(y))[0] * 111.2)
