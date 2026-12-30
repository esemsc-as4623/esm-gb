"""esm-expand: perfect-foresight capacity expansion over a built PyPSA network.

usage: python -m esm.expansion NETWORK.nc --config expansion/<name>.yaml --out DIR
       [--policy carbon|share|both|cap] [--periods 2030 2035] [--snapshots N] [--solver gurobi] [--build-only]

--snapshots N keeps only the first N hours of each period (set-up tests); the full year is the default.
Writes DIR/expanded.nc (solved), capacities.csv (period, bus, carrier, MW new and total), summary.json and
log.txt (every fallback the layer took: default costs, national-mean profiles, missing potentials).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import yaml

from . import build, costs, policy

ARMS = {"carbon": ("carbon_price",), "share": ("clean_share",), "cap": ("co2_cap",),
        "both": ("carbon_price", "clean_share")}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="esm-expand", description=__doc__.split("\n")[0])
    ap.add_argument("network", type=Path)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--policy", choices=sorted(ARMS), default=None, help="policy arm (default: config's)")
    ap.add_argument("--periods", type=int, nargs="*", default=None)
    ap.add_argument("--snapshots", type=int, default=None)
    ap.add_argument("--solver", default=None)
    ap.add_argument("--build-only", action="store_true",
                    help="add periods, candidates and policy inputs, write prepared.nc and log.txt, do not solve")
    a = ap.parse_args(argv)

    import pypsa
    cfg = yaml.safe_load(a.config.read_text())
    base = a.config.parent
    periods = a.periods or cfg["periods"]
    rate = cfg["discount_rate"]
    arm = a.policy or cfg["policy"].get("arm", "carbon")
    for k in ("carbon_price", "clean_share", "co2_cap"):
        cfg["policy"].setdefault(k, {})["enabled"] = k in ARMS[arm]
    table = costs.load(base / cfg["costs"], cfg["price_year"])
    log: list[str] = []
    pot = pd.read_csv(base / cfg["potentials"], comment="#") if cfg.get("potentials") else None
    if pot is not None and cfg.get("potentials_column"):      # e.g. offshore without the protected-site layer
        pot["p_nom_max_mw"] = pot[cfg["potentials_column"]].fillna(pot["p_nom_max_mw"])
        log.append(f"potentials: {cfg['potentials_column']} where given, else p_nom_max_mw")
    bcost = pd.read_csv(base / cfg["boundary_costs"], comment="#") if cfg.get("boundary_costs") else None

    n = pypsa.Network(a.network)
    if a.snapshots:
        n.set_snapshots(n.snapshots[: a.snapshots])
    build.set_periods(n, periods, rate, {int(k): v for k, v in cfg.get("demand_scale", {}).items()})
    build.retire(n, pd.read_csv(base / cfg["retirements"]) if cfg.get("retirements") else None, periods)
    build.add_generator_candidates(n, cfg, table, periods, rate, pot, log)
    build.add_storage_candidates(n, cfg, table, periods, rate)
    if cfg.get("boundary_capability"):
        bc = cfg["boundary_capability"]
        build.set_boundary_capability(n, bc, pd.read_csv(base / bc["file"]), periods[0], log)
    build.add_boundary_candidates(n, cfg, bcost, periods, rate, log)
    if cfg["policy"]["carbon_price"]["enabled"]:
        policy.apply_carbon_price(n, {int(k): v for k, v in cfg["policy"]["carbon_price"]["gbp_per_t"].items()},
                                  cfg["policy"]["carbon_price"].get("embedded_gbp_per_t", 0.0))
    if pot is not None:
        have = set(zip(pot.bus, pot.carrier))
        for (b, c) in n.generators[n.generators.p_nom_extendable][["bus", "carrier"]].drop_duplicates().itertuples(
                index=False):
            if (b, c) not in have and c in set(pot.carrier):
                log.append(f"no potential for {c} at {b}: unbounded")

    a.out.mkdir(parents=True, exist_ok=True)
    if a.build_only:
        (a.out / "log.txt").write_text("\n".join(log) + "\n")
        n.export_to_netcdf(a.out / "prepared.nc")
        ext = {c: int(n.static(c).get(f"{'e' if c == 'Store' else 'p'}_nom_extendable", pd.Series(dtype=bool)).sum())
               for c in ("Generator", "Link", "Store")}
        print(json.dumps({"prepared": str(a.out / "prepared.nc"), "extendable": ext, "log_lines": len(log)}, indent=1))
        return
    status, cond = n.optimize(multi_investment_periods=True, solver_name=a.solver or cfg.get("solver", "gurobi"),
                              solver_options=cfg.get("solver_options", {}),
                              extra_functionality=policy.extra_functionality(cfg, pot))
    (a.out / "log.txt").write_text("\n".join(log) + "\n")
    summary = {"network": str(a.network), "config": str(a.config), "policy_arm": arm, "periods": periods,
               "status": status, "condition": cond, "objective": n.objective}
    if status == "ok":
        n.export_to_netcdf(a.out / "expanded.nc")
        _capacities(n, periods).to_csv(a.out / "capacities.csv", index=False)
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))


def _capacities(n, periods) -> pd.DataFrame:
    rows = []
    for c, col in (("Generator", "p_nom"), ("Link", "p_nom"), ("Store", "e_nom"), ("StorageUnit", "p_nom")):
        df = n.static(c)
        if not len(df):
            continue
        opt = df[f"{col}_opt"] if f"{col}_opt" in df else df[col]
        bus = df["bus"] if "bus" in df else df["bus0"] + "-" + df["bus1"]
        for p in periods:
            act = n.get_active_assets(c, p)
            new = df.build_year.eq(p) & df[f"{col}_extendable"]
            t = pd.DataFrame({"component": c, "period": p, "bus": bus, "carrier": df.carrier,
                              "total": opt.where(act, 0.0), "new": opt.where(new & act, 0.0)})
            rows.append(t.groupby(["component", "period", "bus", "carrier"], as_index=False)[["total", "new"]].sum())
    out = pd.concat(rows)
    return out[(out.total > 1e-3) | (out.new > 1e-3)]


if __name__ == "__main__":
    main()
