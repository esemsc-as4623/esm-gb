"""Stage 1 (day-ahead market) figures: the model's schedule against physical notifications.

stage1_fig1_hourly_by_technology  matched BMUs per technology, hourly, by time step
stage1_fig2_hourly_scatter        gas and wind, generation and its changes, stress hours marked
stage1_fig3_gas_swings            seasonal, within-day and stress-hour generation
stage1_fig4_largest_bmu           the largest BMU of each technology, hourly, by time step
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

from esm.observed import elexon
from esm.viz.figures.common import (
    AXIS,
    BM_TECH,
    DA_CAPTION,
    INK,
    INK2,
    OBS_C,
    PS_UNITS,
    ROOT,
    STEPS,
    TECH_C,
    _assets,
    _bm_sets,
    _caption,
    _hourly_units,
    _model_hourly,
    _save,
    _series,
    _steps,
    shared_nc,
)


def fig_hourly(out: Path, years=(2020,)):
    """Model against observed hourly generation, one row per technology with BM units, one column per time step."""
    from matplotlib.ticker import MaxNLocator
    df = _series()
    keys, dts = _steps(df)
    d = df.loc[f"{years[0]}":f"{years[-1]}"]
    techs = list(BM_TECH)
    W = 2.0 * len(dts) + 2.4
    fig, axes = plt.subplots(len(techs), len(dts), figsize=(W, 2.05 * len(techs) + 0.6), squeeze=False,
                             gridspec_kw={"hspace": 0.42, "wspace": 0.14, "left": 1.9 / W, "right": 0.995,
                                          "top": 0.935, "bottom": 0.04})
    fig.text(0.006, 0.99, "Hourly generation from all technology-specific balancing mechanism units (BMUs)", fontsize=13,
             fontweight="bold", color=INK, va="top")
    vals = pd.concat([d[f"{k}:{tech}_bm"] for tech in techs for k in ["obs", *keys]]) / 1e3
    lo, hi = min(0.0, vals.min()), vals.max()             # one scale for every panel, so magnitudes compare directly
    pad = 0.03 * (hi - lo)
    lim = (lo - (pad if lo < 0 else 0), hi + pad)
    ticks = MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]).tick_values(*lim)
    ticks = ticks[(ticks >= lim[0]) & (ticks <= lim[1])]
    for i, tech in enumerate(techs):
        o = d[f"obs:{tech}_bm"] / 1e3
        ms = {t: d[f"{k}:{tech}_bm"] / 1e3 for k, t in zip(keys, dts)}
        for j, t in enumerate(dts):
            ax = axes[i, j]
            x, y = o, ms[t]
            ok = x.notna() & y.notna()
            if lo < 0:
                ax.axhline(0, color=AXIS, lw=0.5, ls=(0, (1, 1.5)), zorder=0)
                ax.axvline(0, color=AXIS, lw=0.5, ls=(0, (1, 1.5)), zorder=0)
            ax.scatter(x[ok], y[ok], s=1.0, color=TECH_C[tech], lw=0, alpha=0.3, rasterized=True)
            ax.plot(lim, lim, color=INK2, lw=0.6, ls=(0, (3, 2)))
            ax.set_xlim(lim); ax.set_ylim(lim); ax.set_aspect("equal")
            ax.set_xticks(ticks); ax.set_yticks(ticks)
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(False)
            ax.tick_params(labelsize=7, length=2.5)
            ax.text(0.04, 0.97, f"r = {x[ok].corr(y[ok]):.2f}", transform=ax.transAxes, fontsize=7.5, color=INK, va="top")
            if j:
                ax.set_yticklabels([])
            else:
                ax.set_ylabel("model (GW)", fontsize=7.5)
            ax.set_xlabel("observed (GW)", fontsize=7, labelpad=1)
            if i == 0:
                ax.set_title(f"{t} hour time step" + ("s" if t > 1 else ""), fontsize=12, color=INK, pad=8)
        bb = axes[i, 0].get_position()
        fig.text(0.006, bb.y0 + bb.height / 2, BM_TECH[tech][2], fontsize=11, color=INK, va="center", ha="left",
                 linespacing=1.3)
    _caption(fig, "da", DA_CAPTION + " Each panel: all BMUs of the technology matched to a model asset, added up; "
             "one scale for every panel.")
    _save(fig, out, "stage1_fig1_hourly_by_technology")


def _short_name(n) -> str:
    """A model asset's name for a label: underscores as spaces, at most 30 characters."""
    import re
    n = str(n).replace("_", " ").replace("\xa0", " ").replace("*", "").strip()
    n = re.sub(r"\s+", " ", n)
    return n if len(n) <= 30 else n[:29].rstrip() + "\u2026"


LARGEST_CACHE = ROOT / "runs/analysis_egu/fig2e_largest_bmu.parquet"


def _largest_bmus() -> pd.DataFrame:
    """Per technology, the largest BMU (ELEXON register capacity) and the model asset matched to it. One-to-one
    pairs (one asset, one BMU) are preferred, so that the comparison is of the BMU itself, if at least half the size
    of the largest BMU; else the largest BMU's asset and all of that asset's BMUs are compared together."""
    import gzip
    a, _, _ = _assets()
    reg = json.load(gzip.open(sorted(ROOT.glob("data/observed/elexon_bmrs/*/REF_BMU/bmunits_all.json.gz"))[-1]))
    cap = {r["nationalGridBmUnit"]: float(r["generationCapacity"] or 0) for r in reg}
    peak = elexon.tidy_metered().groupby("nationalGridBmUnit").mw.max()
    size = lambda b: cap.get(b) or peak.get(b, 0.0)        # closed BMUs carry 0 in today's register
    rows = []
    for tech, (assets, bmus) in _bm_sets().items():
        owners = {b: [k for k in assets if b in a.at[k, "bmus"].split(",")] for b in bmus}
        if tech == "ps":                                    # one model asset per station, several BMUs each
            st = max(PS_UNITS, key=lambda n: sum(size(b) for b in bmus if b.startswith(PS_UNITS[n])))
            rows.append(dict(tech=tech, name=st, assets=[k for k in assets if k.startswith(st)],
                             bmus=[b for b in bmus if b.startswith(PS_UNITS[st])]))
            continue
        one = [b for b, ks in owners.items() if len(ks) == 1 and a.at[ks[0], "bmus"].count(",") == 0]
        top = max(bmus, key=size)
        best = max(one, key=size) if one else None
        pick = best if best is not None and size(best) >= 0.5 * size(top) else top
        ks = owners[pick]
        bs = sorted({x for k in ks for x in a.at[k, "bmus"].split(",")})
        rows.append(dict(tech=tech, name=_short_name(ks[0]), assets=ks, bmus=bs))
    return pd.DataFrame(rows).set_index("tech")


def _largest_series(rebuild=False) -> tuple[pd.DataFrame, pd.DataFrame]:
    sel = _largest_bmus()
    if LARGEST_CACHE.exists() and not rebuild:
        d = pd.read_parquet(LARGEST_CACHE)
        if all(f"obs:{t}" in d.columns for t in sel.index):
            return d, sel
    u = pd.concat([elexon.tidy_units("PN"), elexon.tidy_units("PN_WIND")])
    cols = {f"obs:{t}": _hourly_units(u, r.bmus).loc["2020"] for t, r in sel.iterrows()}
    for h in STEPS:
        nc = shared_nc("wholesale", 2020, h)
        if nc is None:
            continue
        for t, r in sel.iterrows():
            cols[f"s1|{h}:{t}"] = _model_hourly(nc, r.assets)
    d = pd.DataFrame(cols)
    d.to_parquet(LARGEST_CACHE)
    return d, sel


def fig_largest_bmu(out: Path):
    """Like fig 2, for one BMU per technology: the largest, against its model asset, at each time step."""
    from matplotlib.ticker import MaxNLocator
    d, sel = _largest_series()
    keys, dts = _steps(d)
    techs = list(sel.index)
    W = 2.0 * len(dts) + 2.9
    fig, axes = plt.subplots(len(techs), len(dts), figsize=(W, 2.05 * len(techs) + 0.6),
                             squeeze=False, gridspec_kw={"hspace": 0.42, "wspace": 0.14, "left": 2.6 / W,
                                                         "right": 0.995, "top": 0.935, "bottom": 0.04})
    fig.text(0.006, 0.99, "Hourly generation from the largest technology-specific balancing mechanism unit (BMU)",
             fontsize=13, fontweight="bold", color=INK, va="top")
    for i, tech in enumerate(techs):
        o = d[f"obs:{tech}"]
        vals = pd.concat([o] + [d[f"{k}:{tech}"] for k in keys])
        lo, hi = min(0.0, vals.min()), vals.max()          # one scale per row: assets differ in size tenfold
        pad = 0.03 * (hi - lo)
        lim = (lo - (pad if lo < 0 else 0), hi + pad)
        ticks = MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]).tick_values(*lim)
        ticks = ticks[(ticks >= lim[0]) & (ticks <= lim[1])]
        for j, (k, t) in enumerate(zip(keys, dts)):
            ax = axes[i, j]
            y = d[f"{k}:{tech}"]
            ok = o.notna() & y.notna()
            if lo < 0:
                ax.axhline(0, color=AXIS, lw=0.5, ls=(0, (1, 1.5)), zorder=0)
                ax.axvline(0, color=AXIS, lw=0.5, ls=(0, (1, 1.5)), zorder=0)
            ax.scatter(o[ok], y[ok], s=1.0, color=TECH_C[tech], lw=0, alpha=0.3, rasterized=True)
            ax.plot(lim, lim, color=INK2, lw=0.6, ls=(0, (3, 2)))
            ax.set_xlim(lim); ax.set_ylim(lim); ax.set_aspect("equal")
            ax.set_xticks(ticks); ax.set_yticks(ticks)
            ax.tick_params(labelsize=7, length=2.5)
            r = o[ok].corr(y[ok]) if o[ok].std() > 0 and y[ok].std() > 0 else np.nan
            ax.text(0.04, 0.97, f"r = {r:.2f}", transform=ax.transAxes, fontsize=7.5, color=INK, va="top")
            if j:
                ax.set_yticklabels([])
            else:
                ax.set_ylabel("model (MW)", fontsize=7.5)
            ax.set_xlabel("observed (MW)", fontsize=7, labelpad=1)
            if i == 0:
                ax.set_title(f"{t} hour time step" + ("s" if t > 1 else ""), fontsize=12, color=INK, pad=8)
        bb = axes[i, 0].get_position()
        r = sel.loc[tech]
        who = r["name"] + (f"\nBMU {r.bmus[0]}" if len(r.bmus) == 1 else f"\nall {len(r.bmus)} of its BMUs")
        fig.text(0.006, bb.y0 + bb.height / 2 + 0.006, BM_TECH[tech][2], fontsize=11, color=INK, va="bottom",
                 ha="left", linespacing=1.3)
        fig.text(0.006, bb.y0 + bb.height / 2 - 0.004, f"({who})", fontsize=8, color=INK2, va="top", ha="left",
                 linespacing=1.3)
    _caption(fig, "da",
             "2020. Model: Stage 1 (day-ahead market, one GB node) of the shared run, the model asset matched to "
             "the BMU. Observed: the BMU's physical notifications (its schedule at gate closure), averaged to the "
             "hour.\nThe largest BMU by ELEXON register capacity matched one-to-one with a model asset, if at least "
             "half the size of the largest BMU; otherwise the largest BMU's model asset with all its BMUs.\nPumped "
             "storage: the largest station, all its BMUs. One scale per row.")
    _save(fig, out, "stage1_fig4_largest_bmu")


def fig_scatter(out: Path, years=(2020,)):
    """Model against observed, one panel per time step, for gas turbine, onshore and offshore wind BMUs: hourly generation and its
    change between time steps. Black crosses mark the 1% of hours with the highest residual demand in each year."""
    from matplotlib.ticker import MultipleLocator
    df = _series()
    keys, dts = _steps(df)
    d = df.loc[f"{years[0]}":f"{years[-1]}"]
    res = d["obs:resid"]
    stress = pd.concat([res.loc[str(y)] >= res.loc[str(y)].quantile(0.99) for y in years])
    g = lambda k, s: d[f"{k}:{s}"] / 1e3
    ramp = lambda s, t: s.resample(f"{t}h").mean().diff()
    nice = lambda v, step: step * np.ceil(1.02 * v / step)
    rows = []                                  # (title, unit, legend, per-dt list of (x, y, mark) series, step, colour)
    for tech, label, step in (("gas", "gas turbine", 10), ("wind_on", "onshore wind", 2), ("wind_off", "offshore wind", 2)):
        lev = {t: [(g("obs", f"{tech}_bm"), g(k, f"{tech}_bm"), stress)] for k, t in zip(keys, dts)}
        legend = None
        rmp = {}
        for t, ser in lev.items():
            rmp[t] = []
            for x, y, mk in ser:
                m2 = mk if mk is None or mk is True else mk.resample(f"{t}h").max().astype(bool)
                rmp[t].append((ramp(x, t), ramp(y, t), m2))
        hi = nice(max(max(s.max() for x, y, _ in v for s in (x, y)) for v in lev.values()), step)
        lr = nice(max(max(s.abs().max() for x, y, _ in v for s in (x, y)) for v in rmp.values()), step)
        tech_label = "gas turbine balancing\nmechanism units (BMUs)" if tech == "gas" else f"{label} BMUs"
        rows.append((f"Hourly energy generation\nfrom {tech_label}", "GW", legend, lev, (0, hi), step, TECH_C[tech]))
        rows.append((f"Change in generation\nfrom {label} BMUs\nbetween consecutive\ntime steps", "GW per step",
                     legend, rmp, (-lr, lr), step, TECH_C[tech]))
    W = 2.15 * len(dts) + 2.9
    fig, axes = plt.subplots(len(rows), len(dts), figsize=(W, 2.75 * len(rows) + 0.5), squeeze=False,
                             gridspec_kw={"hspace": 0.45, "wspace": 0.14, "left": 2.7 / W, "right": 0.995,
                                          "top": 0.955, "bottom": 0.05})
    for i, (title, unit, legend, data, lim, step, c) in enumerate(rows):
        for j, t in enumerate(dts):
            ax = axes[i, j]
            if lim[0] < 0:
                ax.axhline(0, color=AXIS, lw=0.5, ls=(0, (1, 1.5)), zorder=0)
                ax.axvline(0, color=AXIS, lw=0.5, ls=(0, (1, 1.5)), zorder=0)
            rtxt = []
            for x, y, mk in data[t]:
                ok = x.notna() & y.notna()
                if mk is True:                         # a whole series drawn as black dots on top
                    ax.scatter(x[ok], y[ok], s=0.6, color=INK, lw=0, alpha=0.35, rasterized=True, zorder=3)
                    rtxt.append(f"r = {x[ok].corr(y[ok]):.2f} Scotland")
                    continue
                m = pd.Series(False, index=x.index) if mk is None else mk.reindex(x.index).fillna(False).astype(bool)
                ax.scatter(x[ok & ~m], y[ok & ~m], s=1.2, color=c, lw=0, alpha=0.3, rasterized=True)
                ax.scatter(x[ok & m], y[ok & m], s=9, marker="x", color=INK, lw=0.6, zorder=4)
                rtxt.append(f"r = {x[ok].corr(y[ok]):.2f}" + (" E&W" if len(data[t]) > 1 else ""))
            ax.plot(lim, lim, color=INK2, lw=0.6, ls=(0, (3, 2)))
            ax.set_xlim(lim); ax.set_ylim(lim); ax.set_aspect("equal")
            ax.xaxis.set_major_locator(MultipleLocator(step)); ax.yaxis.set_major_locator(MultipleLocator(step))
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(False)
            ax.tick_params(labelsize=7.5, length=2.5)
            ax.text(0.04, 0.97, "\n".join(rtxt), transform=ax.transAxes, fontsize=7.5, color=INK, va="top")
            ax.set_xlabel(f"observed ({unit})", fontsize=8)
            if j == 0:
                ax.set_ylabel(f"model ({unit})", fontsize=8)
                bb = ax.get_position()
                fig.text(0.008, bb.y0 + bb.height * 0.62, title, fontsize=10, color=INK, va="center", ha="left",
                         linespacing=1.3)
                fig.legend(handles=[plt.Line2D([], [], ls="", marker="x", color=INK, ms=5, mew=0.9,
                                               label="the 1% of hours with\nhighest residual demand")],
                           loc="center left", bbox_to_anchor=(0.0, bb.y0 + bb.height * 0.14), frameon=False,
                           fontsize=7.5, handletextpad=0.3, borderaxespad=0, labelcolor=INK2)
            else:
                ax.set_yticklabels([])
            if i == 0:
                ax.set_title(f"{t} hour time step" + ("s" if t > 1 else ""), fontsize=12, color=INK, pad=8)
    _caption(fig, "da", DA_CAPTION + " Residual demand: demand outturn minus metered wind; its top 1% of hours "
             "is taken from observations.")
    _save(fig, out, "stage1_fig2_hourly_scatter")


def fig_swings(out: Path, years=(2020,)):
    """Seasonal, day-to-day and within-day gas-turbine BMU generation; one column per series (observed first).
    Under each model panel, hanging below zero, the absolute difference from observed."""
    df = _series()
    keys, dts = _steps(df)
    colour = lambda k, tech="gas": OBS_C if k == "obs" else TECH_C[tech]
    series = ["obs", *keys]
    gas = lambda k, y: df.loc[str(y), f"{k}:gas_bm"] / 1e3
    doy = lambda s: s.set_axis(s.index.dayofyear)
    views = {
        "seasonal": lambda k, y: doy(gas(k, y).resample("D").mean().rolling(31, center=True, min_periods=16).mean()),
    }
    rows = [("Seasonal", "top: 31-day centred mean of\ndaily mean generation\nbottom: residual"),
            ("Within-day", "top: hourly generation\nbottom: mean hourly residual")]
    W = 2.05 * len(series) + 2.6
    fig, axes = plt.subplots(6, len(series), figsize=(W, 12.2), sharey="row", squeeze=False,
                             gridspec_kw={"hspace": 0.38, "wspace": 0.08, "left": 2.5 / W, "right": 0.995,
                                          "top": 0.9, "bottom": 0.05, "height_ratios": [1, 1, 0.7, 0.55, 0.55, 0.55]})
    yr_style = {years[0]: dict(alpha=0.55, lw_scale=0.8), years[-1]: dict(alpha=1.0, lw_scale=1.0)}
    for j, k in enumerate(series):
        c = colour(k)
        for i, view in enumerate(("seasonal",)):
            ax = axes[i, j]
            for y in years:
                v = views[view](k, y)
                st = yr_style[y]
                ax.plot(v.index, v.values, color=c, lw=(1.4 if view == "seasonal" else 0.5) * st["lw_scale"],
                        alpha=st["alpha"])
                if k != "obs":
                    res = (v - views[view]("obs", y)).abs()
                    ax.fill_between(res.index, 0, -res.values, color=c, alpha=0.35 * st["alpha"], lw=0)
            ax.set_xlim(1, 366)
            ax.set_xticks([1, 91, 182, 274], ["Jan", "Apr", "Jul", "Oct"])
        ax = axes[1, j]
        hours = np.arange(24)
        for y in years:
            v = gas(k, y)
            o = gas("obs", y)
            for day, dd in v.groupby(v.index.normalize()):
                if len(dd) == 24:
                    ax.plot(hours, dd.values, color=c, lw=0.3, alpha=0.06, rasterized=True)
            if k != "obs":
                r = (v - o).abs()
                ax.fill_between(hours, 0, -r.groupby(r.index.hour).mean().values, color=c,
                                alpha=0.35 * yr_style[y]["alpha"], lw=0)
        ax.set_xlim(0, 23); ax.set_xticks([0, 6, 12, 18, 23], ["00", "06", "12", "18", "23"])
        axes[0, j].set_title("observed physical\nnotifications for BMUs" if k == "obs" else f"{k.split('|')[1]} hour time step" + ("s" if k.split("|")[1] != "1" else ""),
                             fontsize=11, color=INK, pad=8)
        # stress hours: the 1% of hours with the highest residual demand in each year, ordered by it
        for i, fuel in ((2, "gas_bm"), (3, "coal_bm"), (4, "wind_on_bm"), (5, "wind_off_bm")):
            ax = axes[i, j]
            for y in years:
                res = df.loc[str(y), "obs:resid"]
                hrs = res[res >= res.quantile(0.99)].sort_values(ascending=False).index
                x = np.arange(len(hrs))
                ob = df.loc[hrs, f"obs:{fuel}"] / 1e3
                v = ob if k == "obs" else df.loc[hrs, f"{k}:{fuel}"] / 1e3
                ax.scatter(x, v, s=7, color=colour(k, fuel.removesuffix("_bm")), lw=0, alpha=yr_style[y]["alpha"])
            ax.set_xlim(-2, len(hrs) + 1)
            ax.set_xticks([0, len(hrs) - 1], ["1st", f"{len(hrs)}th"] if i == 5 else [])
            if i == 5 and j == 0:
                ax.set_xlabel("hours with highest residual demand", fontsize=7.5)
            stress = pd.concat([df.loc[str(y)][lambda q: q["obs:resid"] >= q["obs:resid"].quantile(0.99)] for y in years])
            ax.set_ylim(0, 1.08 * stress[[f"{q}:{fuel}" for q in series]].max().max() / 1e3)
        for i in range(6):
            a = axes[i, j]
            a.axhline(0, color=AXIS, lw=0.6)
            for sp in ("top", "right"):
                a.spines[sp].set_visible(False)
            if j:
                a.spines["left"].set_visible(False); a.tick_params(axis="y", left=False)
            a.tick_params(labelsize=7, length=2.5)
    bb2 = axes[2, 0].get_position()
    fig.text(0.008, bb2.y1 - 0.005, "Hourly, during\nhighest residual\ndemand", fontsize=10, color=INK, va="top",
             fontweight="bold", linespacing=1.2)
    fig.text(0.008, bb2.y1 - 0.075, "hourly generation from gas, coal\nand wind BMUs in the 1% of hours\nwith "
             "highest residual\ndemand, ordered\n(residual demand = demand\noutturn \u2212 metered wind)",
             fontsize=7.5, color=INK2, va="top", linespacing=1.3)
    axes[2, 0].set_ylabel("gas (GW)", fontsize=7.5); axes[3, 0].set_ylabel("coal (GW)", fontsize=7.5)
    axes[4, 0].set_ylabel("onshore\nwind (GW)", fontsize=7.5)
    axes[5, 0].set_ylabel("offshore\nwind (GW)", fontsize=7.5)
    for i, (title, how) in enumerate(rows):
        bb = axes[i, 0].get_position()
        fig.text(0.008, bb.y0 + bb.height * 0.62, title, fontsize=10, color=INK, va="center", fontweight="bold")
        fig.text(0.008, bb.y0 + bb.height * 0.36, how, fontsize=7.5, color=INK2, va="center", linespacing=1.3)
        axes[i, 0].set_ylabel("GW", fontsize=7.5)
    from matplotlib.ticker import FuncFormatter
    for a in axes[:, 0]:
        a.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{abs(v):g}"))
    handles = [plt.Line2D([], [], color=INK2, lw=1.4, alpha=yr_style[y]["alpha"], label=str(y)) for y in years]
    handles.append(Patch(facecolor=INK2, alpha=0.35, label="residual: |model \u2212 observed| (below zero)"))
    fig.legend(handles=handles, loc="upper right", ncol=3, frameon=False, bbox_to_anchor=(0.995, 0.995), fontsize=8)
    _caption(fig, "da", DA_CAPTION + " Gas turbine, coal, onshore and offshore wind: the matched BMUs and model "
             "assets.")
    _save(fig, out, "stage1_fig3_gas_swings")
