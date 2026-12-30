"""Policy and security constraints, added to PyPSA's linopy model (extra_functionality).

Arms (config 'policy'): carbon price (in marginal costs, per period), clean-power share (CP30: unabated
gas at most a share of GB generation, per period), CO2 cap (per period), and any combination. A
de-rated capacity margin over peak demand and the per-zone potentials across vintages apply in every arm.
"""
from __future__ import annotations

import pandas as pd


def apply_carbon_price(n, prices: dict, embedded: float = 0.0):
    """Add (price - embedded) x CO2 intensity / efficiency to every emitting generator's marginal cost, per
    period. 'embedded' is the carbon price already in the build's marginal costs (GBP/tCO2)."""
    co2 = n.generators.carrier.map(n.carriers.co2_emissions).fillna(0) / n.generators.efficiency.clip(lower=0.01)
    co2 = co2[co2 > 0]
    if co2.empty or not prices:
        return
    mc = n.get_switchable_as_dense("Generator", "marginal_cost")[co2.index].copy()
    for p, price in prices.items():
        mc.loc[int(p)] += (price - embedded) * co2
    n.generators_t.marginal_cost[co2.index] = mc


def extra_functionality(cfg: dict, potentials: pd.DataFrame | None):
    pol = cfg.get("policy", {})

    def f(n, snapshots):
        m = n.model
        w = n.snapshot_weightings.generators
        p = m["Generator-p"]
        periods = n.investment_periods
        g = n.generators
        gen = g.index[~g.carrier.isin(pol.get("not_generation", []))]
        for per in periods:
            sns = snapshots[snapshots.get_level_values(0) == per]
            ws = w.loc[sns]
            total = (p.loc[sns, gen] * ws).sum()
            share = pol.get("clean_share", {})
            if share.get("enabled"):
                unabated = g.index[g.carrier.isin(share["unabated_carriers"])]
                m.add_constraints((p.loc[sns, unabated] * ws).sum() <= share["max_unabated"] * total,
                                  name=f"clean_share_{per}")
            cap = pol.get("co2_cap", {})
            if cap.get("enabled") and str(per) in {str(k) for k in cap["tonnes"]}:
                inten = (g.carrier.map(n.carriers.co2_emissions).fillna(0) / g.efficiency.clip(lower=0.01))
                em = inten[inten > 0].index
                lim = {str(k): v for k, v in cap["tonnes"].items()}[str(per)]
                m.add_constraints((p.loc[sns, em] * ws * inten[em]).sum() <= lim, name=f"co2_cap_{per}")
            mar = pol.get("capacity_margin", {})
            if mar.get("enabled"):
                _margin(n, m, per, sns, mar)
        if potentials is not None and len(potentials):
            _potentials(n, m, potentials)
        _tie_chargers(n, m)

    return f


def _margin(n, m, per, sns, mar):
    """sum of de-rated capacity of assets active in the period >= (1 + margin) x peak demand of the period."""
    derate = mar["derating"]
    g = n.generators
    active = n.get_active_assets("Generator", per)
    g = g[active & g.carrier.isin(derate)]
    d = g.carrier.map(derate)
    fixed = (g.p_nom[~g.p_nom_extendable] * d[~g.p_nom_extendable]).sum()
    ext = g.index[g.p_nom_extendable]
    lhs = (m["Generator-p_nom"].loc[ext] * d[ext]).sum() if len(ext) else 0
    for c, var, pcol in (("StorageUnit", "StorageUnit-p_nom", "p_nom"), ("Link", "Link-p_nom", "p_nom")):
        df = n.static(c)
        if not len(df) or "carrier" not in df:
            continue
        a = df[n.get_active_assets(c, per) & df.carrier.isin(derate)]
        dd = a.carrier.map(derate)
        fixed += (a[pcol][~a[f"{pcol}_extendable"]] * dd[~a[f"{pcol}_extendable"]]).sum()
        e = a.index[a[f"{pcol}_extendable"]]
        if len(e):
            lhs = lhs + (m[var].loc[e] * dd[e]).sum()
    peak = n.loads_t.p_set.loc[per].sum(axis=1).max() if not n.loads_t.p_set.empty else n.loads.p_set.sum()
    m.add_constraints(lhs >= (1 + mar["margin"]) * peak - fixed, name=f"capacity_margin_{per}")


def _potentials(n, m, pot):
    """potentials: bus, carrier, p_nom_max_mw. Existing plus all vintages of new capacity of that carrier
    at that bus stay below the potential."""
    g = n.generators
    for r in pot.itertuples():
        sel = g[(g.bus == r.bus) & (g.carrier == r.carrier)]
        ext = sel.index[sel.p_nom_extendable]
        if not len(ext):
            continue
        fixed = sel.p_nom[~sel.p_nom_extendable].sum()
        m.add_constraints(m["Generator-p_nom"].loc[ext].sum() <= max(r.p_nom_max_mw - fixed, 0),
                          name=f"potential_{r.bus}_{r.carrier}".replace(" ", "_"))


def _tie_chargers(n, m):
    """A storage candidate's charger and discharger have the same power rating."""
    ch = [l for l in n.links.index if l.endswith(" charger") and n.links.at[l, "p_nom_extendable"]]
    pairs = [(c, c[: -len(" charger")] + " discharger") for c in ch]
    pairs = [(c, d) for c, d in pairs if d in n.links.index]
    if pairs:
        v = m["Link-p_nom"]
        for c, d in pairs:
            m.add_constraints(v.loc[c] - v.loc[d] == 0, name=f"tie_{c}".replace(" ", "_"))
