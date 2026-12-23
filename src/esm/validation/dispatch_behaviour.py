"""System-behaviour tests of the dispatch study: does the model meet residual demand the way GB did?

Compares each run's Stage 1 dispatch (PyPSA-GB wholesale.nc) with ELEXON, hourly, on what a cost-based
dispatch model should reproduce (validation/PLAN.md, Decisions of 2026-12-21 and 2026-12-22):

  1. Timescales: gas output (CCGT + OCGT) split into seasonal (31-day centred mean of daily means),
     day-to-day (daily mean minus seasonal) and within-day (hourly minus daily mean) parts. For each:
     model SD as % of observed (below 100 = smoother than reality) and the model-observed correlation.
  2. Stress hours: mean and maximum gas output in the top 1% and 5% of hours by observed residual demand
     (ELEXON transmission demand minus metered wind), model as % of observed.
  3. Time-step ladder: the measures above against the block length of the A1 runs (1, 2, 3, 4, 6, 12, 24 h),
     both against observed and against the 1-hour run (self-convergence, as for a finite-difference step).
     Ramps there are taken on Δt-block means of both series: a block run's hourly output steps at block
     edges, so its hourly ramps measure the method, not the system.

Also reported, as context and not targets: pumped-storage and coal energy, price SD (a cost-based model
cannot represent the capacity market, balancing actions or forward-bought fuel behind them).

Usage:
    esm-dispatch-behaviour runs/<stage A run> runs/<stage B run> ... --out runs/analysis_dispatch_behaviour
Writes metrics.csv, ladder.csv, runs.md (what every run does) and, with matplotlib, fig_*.png.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from esm.observed import elexon

# What every arm does, spelled out (overlay/config/studies/esm-gb.yaml). All: Zonal network, Stage 1 only
# (wholesale, copperplate), rolling day-ahead 24 h + 24 h look-ahead, full calendar year, marginal costs from
# fuel and carbon prices (no empirical calibration), scarcity pricing off, interconnector flows fixed to observed.
ARMS = {
    "A0_noramp": "LP, no ramp limits",
    "A1_ramp": "LP with upstream's ramp limits (CCGT 50%/h, OCGT 100%/h of capacity); upstream's default",
    "A2_uclin": "A1 + linearised unit commitment (minimum stable output, start costs, minimum up/down times as an LP relaxation)",
    "A3_ucmilp": "A1 + MILP unit commitment",
    "B1_ramp_dailygas": "A1 with the daily gas System Average Price instead of the annual gas price",
    "E1_ramp_jrceff": "A1 with per-unit thermal efficiencies (JRC Open Power Plants Database) instead of one per carrier",
    "E2_uclin_jrceff": "A2 with per-unit thermal efficiencies (JRC)",
    "D0_dailygas_jrceff": "LP without ramp limits (A0), daily gas price and per-unit JRC efficiencies: the formulation kept after Stages A-C",
    "D1_dailygas_jrceff_mel": "D0 with each gas and coal station capped monthly at its mean declared availability (ELEXON MEL)",
    "D2_uclin_dailygas_jrceff_mel": "D1 with linearised unit commitment (as A2)",
}
COMMON = ("All runs: Zonal network, wholesale stage only, rolling day-ahead (24 h + 24 h look-ahead), full year, "
          "fuel+carbon marginal costs, scarcity pricing off, interconnector flows fixed to observed. "
          "'<h>h' = hourly data solved in h-hour blocks.")
SCENARIO = re.compile(r"^Dispatch_(?P<year>\d{4})_(?P<arm>.+)_(?P<dt>\d+)h$")
COLORS = {"Observed": "#191919", 0: "#257de0", 1: "#f47230", 2: "#00b894", 3: "#f2a600"}


def describe(arm: str, dt: int) -> str:
    base = ARMS.get(arm, arm)
    return base + ("" if dt == 1 else f"; {dt}-hour blocks")


def _hourly(s: pd.Series) -> pd.Series:
    s.index = pd.to_datetime(s.index, utc=True).tz_convert(None)
    return s.resample("h").mean()


def observed(years: list[int], benchmark: str = "outturn") -> pd.DataFrame:
    """Hourly ELEXON series (UTC, hour start): gas, coal, pumped-storage generation, residual demand, price.

    benchmark "outturn": metered generation (FUELHH), which includes the system operator's balancing actions.
    benchmark "pn": the sum of the units' physical notifications by fuel, the market's own schedule at gate
    closure before balancing; the counterpart of an unconstrained market model. Residual demand and price
    are the same in both.
    """
    lo, hi = f"{min(years)}-01-01", f"{max(years) + 1}-01-01"
    f = elexon.load_raw("FUELHH")
    f["t"] = pd.to_datetime(f.startTime, utc=True)
    f = f[(f.t >= lo) & (f.t < hi)].pivot_table(index="t", columns="fuelType", values="generation", aggfunc="mean")
    d = elexon.load_raw("DEMAND")
    d["t"] = pd.to_datetime(d.startTime, utc=True)
    d = d[(d.t >= lo) & (d.t < hi)].drop_duplicates("t").set_index("t")
    p = elexon.tidy_price()
    p["t"] = pd.to_datetime(p.time, utc=True)
    p = p[(p.t >= lo) & (p.t < hi)].set_index("t").value
    o = pd.DataFrame({"gas": _hourly(f["CCGT"] + f["OCGT"]), "coal": _hourly(f["COAL"].copy()),
                      "ps": _hourly(f["PS"].clip(lower=0)), "price": _hourly(p.copy())})
    o["resid"] = _hourly(d.initialTransmissionSystemDemandOutturn.astype(float)) - _hourly(f["WIND"].copy())
    if benchmark == "pn":
        u = elexon.tidy_units("PN")
        u = u[(u.time >= lo) & (u.time < hi)]
        w = u.pivot_table(index="time", columns="fuel", values="mw", aggfunc="sum")
        o["gas"] = _hourly(w["CCGT"] + w["OCGT"])
        o["coal"] = _hourly(w["COAL"].copy())
        o["ps"] = _hourly(w["PS"].clip(lower=0))
    return o


def model(nc: Path, price_csv: Path) -> pd.DataFrame:
    """Hourly model series from a PyPSA-GB wholesale.nc (snapshots are written hourly for every block length)."""
    ds = xr.open_dataset(nc)
    t = pd.to_datetime(ds["snapshots_snapshot"].values)
    p = ds["generators_t_p"].to_pandas()
    p.index = t
    car = ds["generators_carrier"].to_series().reindex(p.columns).values
    by = p.T.groupby(car).sum().T
    su = ds["storage_units_t_p"].to_pandas()
    su.index = t
    phs = ds["storage_units_carrier"].to_series().reindex(su.columns).eq("Pumped Storage Hydroelectricity").values
    zero = pd.Series(0.0, index=t)
    price = pd.read_csv(price_csv, index_col=0, parse_dates=True)["wholesale_price"]
    return pd.DataFrame({"gas": by.get("CCGT", zero) + by.get("OCGT", zero), "coal": by.get("coal", zero),
                         "ps": su.loc[:, phs].sum(axis=1).clip(lower=0), "price": price.reindex(t).values}, index=t)


def find_runs(run_dirs: list[Path]) -> pd.DataFrame:
    rows = []
    for run in run_dirs:
        for d in sorted((run / "outputs").glob("Dispatch_*")):
            m = SCENARIO.match(d.name)
            if not m:
                continue
            nc = d / "resources" / "market" / f"{d.name}_wholesale.nc"
            if nc.exists():
                rows.append({"scenario": d.name, "year": int(m["year"]), "arm": m["arm"], "dt": int(m["dt"]),
                             "nc": nc, "price_csv": nc.with_name(f"{d.name}_wholesale_price.csv"), "run": run.name})
    return pd.DataFrame(rows)


def timescales(x: pd.Series) -> dict[str, pd.Series]:
    day = x.resample("D").mean()
    seasonal = day.rolling(31, center=True, min_periods=16).mean()
    return {"seasonal": seasonal, "day_to_day": day - seasonal,
            "within_day": x - day.reindex(x.index, method="ffill")}


def metrics(m: pd.DataFrame, o: pd.DataFrame, dt: int = 1) -> dict[str, float]:
    """The behaviour measures of one run against ``o``; ramps are also taken on dt-hour block means of both."""
    o = o.loc[m.index]
    out = {}
    tm, to = timescales(m.gas), timescales(o.gas)
    for k in tm:
        a, b = tm[k].dropna(), to[k].dropna()
        a, b = a.loc[a.index.intersection(b.index)], b.loc[a.index.intersection(b.index)]
        out[f"gas_{k}_sd_pct"] = 100 * a.std() / b.std()
        out[f"gas_{k}_r"] = a.corr(b)
    out["gas_hourly_r"] = m.gas.corr(o.gas)
    out["gas_energy_pct"] = 100 * m.gas.sum() / o.gas.sum()
    out["gas_mae_pct_of_mean"] = 100 * (m.gas - o.gas).abs().mean() / o.gas.mean()
    ramp_m, ramp_o = m.gas.diff().abs(), o.gas.diff().abs()
    out["gas_ramp_p99_pct"] = 100 * ramp_m.quantile(0.99) / ramp_o.quantile(0.99)
    bm, bo = m.gas.resample(f"{dt}h").mean(), o.gas.resample(f"{dt}h").mean()
    out["gas_block_ramp_p99_pct"] = 100 * bm.diff().abs().quantile(0.99) / bo.diff().abs().quantile(0.99)
    for q in (0.99, 0.95):
        top = o.resid >= o.resid.quantile(q)
        tag = f"top{round(100 * (1 - q))}"
        out[f"gas_{tag}_mean_pct"] = 100 * m.gas[top].mean() / o.gas[top].mean()
        out[f"gas_{tag}_max_pct"] = 100 * m.gas[top].max() / o.gas[top].max()
    out["gas_max_pct"] = 100 * m.gas.max() / o.gas.max()
    out["ps_energy_pct"] = 100 * m.ps.sum() / o.ps.sum()
    out["coal_energy_pct"] = 100 * m.coal.sum() / o.coal.sum()
    out["price_sd_pct"] = 100 * m.price.std() / o.price.std()
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", type=Path, nargs="+", help="run directories (runs/<run_id>) holding Dispatch_* outputs")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--benchmark", choices=("outturn", "pn"), default="outturn",
                    help="observed generation: metered outturn (default) or physical notifications (pre-balancing)")
    ap.add_argument("--plot-arms", nargs="+", default=["A1_ramp", "A2_uclin", "E1_ramp_jrceff", "D0_dailygas_jrceff"],
                    help="arms in the timescale and stress figures (hourly runs, at most 4)")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    runs = find_runs(args.runs)
    if runs.empty:
        raise SystemExit("!! no Dispatch_<year>_<arm>_<h>h outputs found")
    obs = observed(sorted(runs.year.unique()), args.benchmark)
    series, rows = {}, []
    for r in runs.itertuples():
        m = model(r.nc, r.price_csv)
        series[r.scenario] = m
        rows.append({"scenario": r.scenario, "year": r.year, "arm": r.arm, "dt_h": r.dt,
                     "what_it_does": describe(r.arm, r.dt), **metrics(m, obs, r.dt)})
        print(f"   {r.scenario}", flush=True)
    table = pd.DataFrame(rows).sort_values(["year", "arm", "dt_h"])
    table.to_csv(args.out / "metrics.csv", index=False)

    # self-convergence of the A1 ladder: each block length against the 1-hour run
    ladder = []
    for year, g in table[table.arm.eq("A1_ramp")].groupby("year"):
        ref = series.get(f"Dispatch_{year}_A1_ramp_1h")
        if ref is None:
            continue
        for r in g.itertuples():
            m = series[r.scenario]
            row = {"year": year, "dt_h": r.dt_h,
                   **metrics(m, obs.assign(**{k: ref[k] for k in ("gas", "coal", "ps", "price")}).loc[ref.index], r.dt_h)}
            ladder.append({"year": year, "dt_h": r.dt_h, "vs": "1h run",
                           **{k: v for k, v in row.items() if k not in ("year", "dt_h")}})
    pd.DataFrame(ladder).to_csv(args.out / "ladder_vs_1h.csv", index=False)

    with open(args.out / "runs.md", "w") as f:
        f.write("| Scenario | Run directory | What it does |\n|---|---|---|\n")
        for r in runs.sort_values("scenario").itertuples():
            f.write(f"| {r.scenario} | {r.run} | {describe(r.arm, r.dt)} |\n")
        gen = ("FUELHH metered generation (CCGT+OCGT, COAL, PS)" if args.benchmark == "outturn" else
               "physical notifications summed by fuel (CCGT+OCGT, COAL, PS; pre-balancing market schedule)")
        f.write(f"\n{COMMON}\n\nObserved: ELEXON {gen}, DEMAND (transmission demand), MID (APXMIDP), "
                f"hourly means, UTC.\n")
    try:
        plots(table, pd.DataFrame(ladder), series, obs, args.out, args.plot_arms)
    except ImportError:
        print("   (matplotlib not installed: tables only; uv run --extra plots ...)")
    print(f">> {args.out}")


def plots(table: pd.DataFrame, ladder: pd.DataFrame, series: dict, obs: pd.DataFrame, out: Path,
          plot_arms: list[str]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, ink2, grid = "#191919", "#666666", "#e6e6e6"
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": ink2, "axes.labelcolor": ink, "xtick.color": ink2,
                         "ytick.color": ink2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "grid.color": grid, "grid.linewidth": 0.8, "axes.titleweight": "bold", "legend.frameon": False})
    hourly = table[table.dt_h.eq(1)]
    arms = [a for a in plot_arms if a in set(hourly.arm)][:4]
    foot = lambda used: "  ".join(f"{a}: {ARMS[a]}." for a in used) + "\n" + COMMON  # noqa: E731

    # 1. timescales: SD % and r, per arm, per year
    scales = ["seasonal", "day_to_day", "within_day"]
    years = sorted(hourly.year.unique())
    fig, axs = plt.subplots(2, len(years), figsize=(5.5 * len(years), 6.4), sharey="row", squeeze=False)
    width = 0.8 / max(len(arms), 1)
    for j, y in enumerate(years):
        d = hourly[hourly.year.eq(y)].set_index("arm")
        for i, a in enumerate(arms):
            if a not in d.index:
                continue
            x = np.arange(len(scales)) + (i - (len(arms) - 1) / 2) * width
            axs[0, j].bar(x, [d.loc[a, f"gas_{s}_sd_pct"] for s in scales], width * 0.92, color=COLORS[i], label=a)
            axs[1, j].bar(x, [d.loc[a, f"gas_{s}_r"] for s in scales], width * 0.92, color=COLORS[i], label=a)
        axs[0, j].axhline(100, color=ink, lw=1.2)
        axs[0, j].set_title(str(y))
        for k in (0, 1):
            axs[k, j].set_xticks(range(len(scales)), ["seasonal", "day-to-day", "within-day"])
    axs[0, 0].set_ylabel("Gas variability, model SD\nas % of observed")
    axs[1, 0].set_ylabel("Correlation with observed")
    axs[1, 0].set_ylim(0, 1)
    axs[0, -1].legend(fontsize=8.5, loc="upper right")
    fig.suptitle("Gas output by timescale: how much of each kind of variation the model reproduces",
                 x=0.01, ha="left", fontweight="bold")
    fig.text(0.01, -0.07, foot(arms), color=ink2, fontsize=7.5, wrap=True)
    fig.tight_layout()
    fig.savefig(out / "fig_timescales.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    # 2. stress hours
    keys = [("gas_top1_mean_pct", "Top 1%: mean"), ("gas_top1_max_pct", "Top 1%: max"),
            ("gas_top5_mean_pct", "Top 5%: mean"), ("gas_top5_max_pct", "Top 5%: max")]
    fig, axs = plt.subplots(1, len(years), figsize=(5.5 * len(years), 3.8), sharey=True, squeeze=False)
    for j, y in enumerate(years):
        d = hourly[hourly.year.eq(y)].set_index("arm")
        for i, a in enumerate(arms):
            if a not in d.index:
                continue
            x = np.arange(len(keys)) + (i - (len(arms) - 1) / 2) * width
            axs[0, j].bar(x, [d.loc[a, k] for k, _ in keys], width * 0.92, color=COLORS[i], label=a)
        axs[0, j].axhline(100, color=ink, lw=1.2)
        axs[0, j].set_ylim(80, 125)
        axs[0, j].set_xticks(range(len(keys)), [n for _, n in keys], fontsize=8.5)
        axs[0, j].set_title(str(y))
    axs[0, 0].set_ylabel("Gas output, model as % of observed")
    axs[0, -1].legend(fontsize=8.5, loc="upper right")
    fig.suptitle("Gas output in the highest residual-demand hours", x=0.01, ha="left", fontweight="bold")
    fig.text(0.01, -0.12, "Residual demand = ELEXON transmission demand minus metered wind; hours ranked on observed.\n"
             + foot(arms), color=ink2, fontsize=7.5, wrap=True)
    fig.tight_layout()
    fig.savefig(out / "fig_stress_hours.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    # 3. ladder: against observed and against the 1-hour run
    lad = table[table.arm.eq("A1_ramp")]
    if lad.dt_h.nunique() > 1:
        show = [("gas_within_day_sd_pct", "within-day SD"), ("gas_day_to_day_sd_pct", "day-to-day SD"),
                ("gas_seasonal_sd_pct", "seasonal SD"), ("gas_top1_mean_pct", "top-1% stress mean"),
                ("gas_block_ramp_p99_pct", "ramp P99 (Δt-block means)")]
        fig, axs = plt.subplots(len(years), 2, figsize=(11, 3.8 * len(years)), sharex=True, squeeze=False)
        for j, y in enumerate(years):
            for col, (src, title) in enumerate([(lad[lad.year.eq(y)], "against observed"),
                                                (ladder[ladder.year.eq(y)] if len(ladder) else None, "against the 1-hour run")]):
                ax = axs[j, col]
                if src is None or src.empty:
                    continue
                src = src.sort_values("dt_h")
                for i, (k, name) in enumerate(show):
                    c = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"][i]
                    ax.plot(src.dt_h, src[k], color=c, lw=2, marker="o", ms=5, label=name)
                ax.axhline(100, color=ink, lw=1.2)
                ax.set_xscale("log", base=2)
                ax.set_xticks([1, 2, 3, 4, 6, 12, 24], ["1", "2", "3", "4", "6", "12", "24"])
                ax.set_title(f"{y}: {title}", loc="left")
                ax.set_ylabel("% (100 = same)")
            axs[j, 0].set_xlabel("Block length Δt (hours)")
            axs[j, 1].set_xlabel("Block length Δt (hours)")
        handles, labels = axs[0, 0].get_legend_handles_labels()
        fig.legend(handles, labels, loc="upper center", ncol=5, fontsize=8.5, bbox_to_anchor=(0.5, 0.965))
        fig.suptitle("Time-step ladder (A1): where does the block length start to change system behaviour?",
                     x=0.01, ha="left", fontweight="bold")
        fig.text(0.01, -0.03, f"A1_ramp: {ARMS['A1_ramp']}, solved in Δt-hour blocks (block-mean inputs, output held "
                 f"within each block).\n" + COMMON, color=ink2, fontsize=7.5, wrap=True)
        fig.tight_layout(rect=(0, 0, 1, 0.94))
        fig.savefig(out / "fig_timestep_ladder.png", dpi=150, bbox_inches="tight")
        plt.close(fig)


if __name__ == "__main__":
    main()
