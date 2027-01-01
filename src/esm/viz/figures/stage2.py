"""Stage 2 (balancing mechanism) figures: the model's physical output against metered output.

stage2_fig1_BM_assets                  model assets, their BMUs, energy, and which have their own ELEXON prices
stage2_fig2_annual_region_validation   assets with and without BMUs, GB and by region
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

from esm.observed import elexon
from esm.viz.figures.common import (
    ASSET_GROUPS,
    AXIS,
    DESNZ,
    GRID,
    INK,
    INK2,
    NORTH_TO_SOUTH,
    PS_UNITS,
    ROOT,
    SHARED,
    _K,
    _assets,
    _caption,
    _gb_outline,
    _regions,
    _save,
    _size,
    _tokens,
    _zone_outlines,
    assign_region,
)


def _missing_in(missing, title, fuels):
    m = missing[missing.fuel.isin(fuels)]
    if title in ("Onshore wind", "Offshore wind"):
        m = m[m.plant_type.eq(title.split()[0].lower())]
    return m


def _scatter_missing(ax, m, step, **kw):
    """One x per BMU; BMUs at the same coordinates side by side, `step` apart in x units."""
    g = m.groupby(["lon", "lat"]).lon
    x = m.lon * _K + (g.cumcount() - (g.transform("size") - 1) / 2) * step
    ax.scatter(x, m.lat, marker="x", color=INK, zorder=4, **kw)


def _asset_table(ax, d, obs_twh, mf, c):
    """Table in its own axes: rows = with BMU / no BMU / embedded per zone / unmatched BMU /
    unlocated BMU. Panels with zonal aggregates carry their key above the header."""
    ax.axis("off"); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    if d.zonal.any():
        ax.scatter([0.03], [1.13], s=28, marker="s", facecolor="none", edgecolor=AXIS, lw=0.5, hatch="//////",
                   hatchcolor=c, clip_on=False, zorder=5)
        ax.text(0.08, 1.13, "embedded capacity, one aggregate per zone", fontsize=6.8, color=INK, va="center")
    cols = [0.70, 0.97]                             # right edges: model TWh, observed TWh
    kw = dict(fontsize=6.8, color=INK2, va="center", ha="right")
    for x, h in zip(cols, ["model\nTWh", "observed\nTWh"]):
        ax.text(x, 0.92, h, linespacing=1.05, **kw)
    rows = []
    b, nb, z = d[d.bmu], d[~d.bmu & ~d.zonal], d[d.zonal]
    if len(b):
        rows.append(("bmu", f"{len(b)} with BMU", b.twh.sum(), obs_twh))
    if len(nb):
        rows.append(("open", f"{len(nb)} with no BMU", nb.twh.sum(), None))
    if len(z):
        rows.append(("zonal", f"{len(z)} zonal aggregates", z.twh.sum(), None))
    un, mf = mf[mf.lat.isna()], mf[mf.lat.notna()]
    if len(mf):
        rows.append(("miss", f"{len(mf)} unmatched BMUs", None, mf.twh.sum()))
    if len(un):
        rows.append(("unlocated", f"unlocated BMUs\n({', '.join(un.index)})", None, un.twh.sum()))
    f = lambda v: "\u2013" if v is None else f"{v:.1f}"
    for k, (kind, n, tm, to) in enumerate(rows):
        y = 0.66 - k * 0.19
        mk = dict(zorder=5, clip_on=False)
        if kind == "bmu":
            ax.scatter([0.03], [y], s=20, facecolor=c, edgecolor=INK, lw=0.5, **mk)
        elif kind == "open":
            ax.scatter([0.03], [y], s=20, facecolor="white", edgecolor=c, lw=0.8, **mk)
        elif kind == "zonal":
            ax.scatter([0.03], [y], s=28, marker="s", facecolor="none", edgecolor=AXIS, lw=0.5,
                       hatch="//////", hatchcolor=c, **mk)
        elif kind == "miss":
            ax.scatter([0.03], [y], s=16, marker="x", color=INK, lw=0.8, **mk)
        ax.text(0.08, y, n, **{**kw, "ha": "left", "color": INK})
        for x, v in zip(cols, [tm, to]):
            ax.text(x, y, f(v), **kw)


def _upstream_bmu_map() -> tuple[pd.DataFrame, bool]:
    """Upstream's BMU -> generator mapping that Stage 2 used for its ELEXON bids and offers, and whether it is exact.

    Exact: the file collected with the shared run. Otherwise a local rebuild from the run's network
    (scripts/generators/build_bmu_mapping.py) without the ELEXON supplementary pass, which adds ~55 BMUs on the HPC."""
    name = SHARED.format(year=2020, h=1)
    hits = sorted(ROOT.glob(f"runs/*network_zonal*/outputs/{name}/resources/generators/{name}_bmu_mapping.csv"))
    exact = bool(hits)
    m = pd.read_csv(hits[-1] if exact else ROOT / "runs/analysis_egu/upstream_bmu_mapping_rebuilt.csv")
    m["bmu"] = m.bmu_id.str.replace(r"^[TEM]_", "", regex=True)
    return m, exact


def _bmu_bubbles(ax, a, fig):
    """Table of model assets matched to BMUs, ordered by installed capacity, in points (1 data unit = 1 pt) so bubble
    areas use the maps' scale. 'Partly in the BM': REPD phases that share BMUs whose registered capacity covers only
    part of the phases (below 95% of their summed installed capacity); every other matched asset is 'wholly'."""
    pos = ax.get_position()
    W = fig.get_size_inches()[0] * 72 * pos.width
    X_TECH, X_ROW, X_N, X_P, X_GW, X0, gap = 0.0, 150.0, 248.0, 300.0, 350.0, 362.0, 2.5
    fs = 6.8
    d_all = a[a.bmu].copy()
    m, exact = _upstream_bmu_map()
    up = dict(zip(m.bmu, m.generator_name))
    d_all["priced"] = [any(up.get(b.strip()) == n for b in str(r.bmus).split(",")) for n, r in d_all.iterrows()]
    grp = d_all.groupby("bmus")
    size, cap, inst = grp.p_nom.transform("size"), grp.bm_mw.transform("sum"), grp.p_nom.transform("sum")
    phases = d_all.carrier.isin(["wind_onshore", "wind_offshore"]) & size.gt(1)
    d_all["partial"] = phases & cap.lt(0.95 * inst) & ~d_all.bm_from_peak
    ax.set_xlim(0, W)
    y = 30.0
    ax.scatter([X0 + 6], [y], s=60, facecolor=INK2, edgecolor=INK, lw=0.4, zorder=3)
    ax.scatter([X0 + 6], [y], s=22, marker="x", color="white", lw=0.75, zorder=4)
    ax.text(X0 + 18, y, "no BMU-specific ELEXON bids and offers in Stage 2: upstream's own BMU mapping does not link "
            "this asset to its BMUs,\nso Stage 2 prices it at its technology's median"
            + ("" if exact else " (from a local rebuild of that mapping; the exact file comes with the next run)"),
            fontsize=fs, color=INK, va="center", linespacing=1.2)
    y = 0.0
    ax.text(X_N, y, "assets", fontsize=fs, color=INK2, ha="right", va="center")
    ax.text(X_P, y, "with own\nprices", fontsize=fs, color=INK2, ha="right", va="center", linespacing=1.05)
    ax.text(X_GW, y, "installed GW", fontsize=fs, color=INK2, ha="right", va="center",
            linespacing=1.05)
    ax.text(X0, y, "assets ordered by installed capacity in the ELEXON BMU register (circle area)", fontsize=fs, color=INK2, va="center")
    y -= 14
    ax.plot([0, W], [y, y], color=AXIS, lw=0.6)
    for t, _, _, c in ASSET_GROUPS:
        d = d_all[d_all.group.eq(t)].sort_values("bm_mw", ascending=False)
        if d.empty:
            continue
        top = y
        for label, dd in (("wholly in the BM", d[~d.partial]), ("partly in the BM", d[d.partial])):
            if dd.empty:
                continue
            dia = np.sqrt(_size(dd.bm_mw.values))
            note = dd[dd.bm_from_peak]
            h = max(dia.max(), 9.0, 20.0 if len(note) else 0)
            yc = y - h / 2 - 3
            xs, x = [], X0
            for di in dia:
                xs.append(x + di / 2); x += di + gap
            dash = dd.bm_from_peak.to_numpy()
            nop = ~dd.priced.to_numpy()
            if nop.any():
                ax.scatter(np.array(xs)[nop], [yc] * int(nop.sum()), s=np.clip(dia[nop] ** 2 * 0.35, 6, 40),
                           marker="x", color="white", lw=0.75, zorder=4)
            ax.scatter(np.array(xs)[~dash], [yc] * int((~dash).sum()), s=_size(dd.bm_mw[~dash]), facecolor=c,
                       edgecolor=INK, lw=0.4, zorder=3)
            if dash.any():
                ax.scatter(np.array(xs)[dash], [yc] * int(dash.sum()), s=_size(dd.bm_mw[dash]), facecolor=c,
                           edgecolor=INK, lw=0.9, linestyle=(0, (2, 1.5)), zorder=3)
            ax.text(X_ROW, yc, label, fontsize=fs, color=INK, va="center")
            ax.text(X_N, yc, f"{len(dd)}", fontsize=fs, color=INK, ha="right", va="center")
            ax.text(X_P, yc, f"{int(dd.priced.sum())}", fontsize=fs, color=INK, ha="right", va="center")
            gw = dd.bm_mw.sum() / 1e3
            ax.text(X_GW, yc, f"{gw:.1f}" if gw >= 0.05 else "<0.1", fontsize=fs, color=INK, ha="right", va="center")
            if len(note):
                lines = []
                for bmus, nn in note.groupby("bmus", sort=False):
                    k = nn.p_nom.idxmax()
                    names = " and ".join(nn.sort_values("p_nom", ascending=False).index)
                    lines.append(f"{names}, closed since 2020\npeak output in 2020 = "
                                 f"{a.at[k, 'bm_peak_mw']:,.0f} MW")
                ax.text(x + 8, yc, "\n".join(lines), fontsize=fs, color=INK, va="center", linespacing=1.25)
            y = yc - h / 2 - 3
        ax.text(X_TECH, (top + y) / 2, t.replace(chr(10), " "), fontsize=10, color=INK, va="center")
        ax.plot([0, W], [y, y], color=GRID, lw=0.6)
    ax.set_ylim(y - 2, 40); ax.set_aspect("equal", adjustable="datalim"); ax.axis("off"); ax.set_anchor("N")


def fig_assets(out: Path):
    a, obs, missing = _assets()
    fig = plt.figure(figsize=(16, 15.5))
    outer = fig.add_gridspec(2, 1, height_ratios=[11, 3.6], hspace=0.05, left=0.01, right=0.99, top=0.995,
                             bottom=0.075)
    gs = outer[0].subgridspec(2, 6, width_ratios=[1.2, 1.2, 1, 1, 1, 1], wspace=0.06, hspace=0.12)

    def draw(ax, d, c, big=False):
        sc = 1.0                                                  # one size scale in every panel
        order = d.sort_values("p_nom", ascending=False)          # large first, small on top
        nb, b, z = order[~order.bmu & ~order.zonal], order[order.bmu], order[order.zonal]
        ax.scatter(nb.lon * _K, nb.lat, s=_size(nb.p_nom) * sc, facecolor="white", edgecolor=c, lw=0.6, zorder=2)
        ax.scatter(b.lon * _K, b.lat, s=_size(b.p_nom) * sc, facecolor=c, edgecolor=INK, lw=0.5, alpha=0.9, zorder=3)
        if not big:     # embedded zonal aggregates only in their own panels (onshore wind, solar)
            ax.scatter(z.lon * _K, z.lat, s=_size(z.p_nom) * sc, marker="s", facecolor="none", edgecolor=AXIS,
                       lw=0.5, hatch="//////", hatchcolor=c, zorder=1)

    ax = fig.add_subplot(gs[:, 0:2]); _gb_outline(ax, east=2.4)
    ax.set_ylim(49.8, 62.5)                                          # room for the legend above Shetland
    _zone_outlines(ax)
    for t, _, _, c in ASSET_GROUPS:
        draw(ax, a[a.group.eq(t) & ~a.zonal], c, big=True)
    _scatter_missing(ax, missing, 0.09, s=14, lw=0.8, clip_on=False)
    tech = [Patch(facecolor=c, edgecolor="none", label=t.replace("\n", " ")) for t, _, _, c in ASSET_GROUPS]
    L = lambda **k: plt.Line2D([], [], ls="", **k)
    other = [L(marker="o", markerfacecolor=INK2, markeredgecolor=INK, markersize=7,
               label="asset with one or more BMUs"),
             L(marker="o", markerfacecolor="white", markeredgecolor=INK2, markersize=7, label="asset with no BMU"),
             L(marker="x", color=INK, markersize=6, label="BMU with output in 2020,\nbut no matched model asset")]
    other += [L(marker="o", markerfacecolor="none", markeredgecolor=INK2, markersize=np.sqrt(_size(mw)),
                label=f"{mw:,} MW installed capacity") for mw in (100, 500, 1500)]
    ax.legend(handles=tech + other, ncols=3, loc="upper center", frameon=False, fontsize=7.5,
              bbox_to_anchor=(0.5, 1.0), labelspacing=1.0, handletextpad=0.6, columnspacing=1.2)
    for n, (t, _, fuels, c) in enumerate(ASSET_GROUPS):
        cell = gs[n // 4, 2 + n % 4].subgridspec(2, 1, height_ratios=[3.3, 1.0], hspace=0.02)
        ax = fig.add_subplot(cell[0]); _gb_outline(ax)
        d = a[a.group.eq(t)]
        draw(ax, d, c)
        mf = _missing_in(missing, t, fuels)
        _scatter_missing(ax, mf, 0.18, s=10, lw=0.7)
        ax.set_title(t.replace("\n", " "), loc="left", fontsize=10, color=INK, pad=2)
        _asset_table(fig.add_subplot(cell[1]), d, obs[t], mf, c)
    bx = fig.add_subplot(outer[1]); _bmu_bubbles(bx, a, fig)
    _caption(fig, "bm",
             "A Balancing Mechanism Unit (BMU) is the unit in which generation is registered under the Balancing and "
             "Settlement Code. Each BMU is metered and settled as one unit, so a model asset matched to one or\nmore "
             "BMUs can be compared with observations asset by asset. All values are for 2020. Model TWh: physical "
             "dispatch after the balancing mechanism (Stage 2) of the shared run. Observed TWh: ELEXON B1610\n"
             "settlement-metered output of the matched BMUs.")
    _save(fig, out, "stage2_fig1_BM_assets")
    a.to_csv(out / "fig_assets_bmu.csv"); missing.to_csv(out / "fig_assets_missing_bmus.csv")


# ---------------------------------------------------------------------------------------------- non-BMU validation
# technology (ASSET_GROUPS order): label, colour group, model carriers, DESNZ regional columns, ELEXON fuel, plant_type
# DESNZ regional generation columns behind each asset group (renewables only; DESNZ publishes no regional series
# for gas, coal, oil or nuclear, and DUKES 5.6 is UK-wide). Pumped storage is wholly in the BM, so the hydro group's
# observed total is DESNZ hydro (natural flow) plus pumped storage's metered output.
DESNZ_COLS = {"Biomass, waste\nand biogas": ["Landfill gas", "Sewage gas", "AD", "Biomass and waste"],
              "Hydro and\npumped storage": ["Hydro"], "Onshore wind": ["Onshore Wind"],
              "Offshore wind": ["Offshore Wind"], "Solar": ["Solar PV"]}


LANDING = ROOT / "models/pypsa-gb/overlay/config/esm/repd_offshore_landing_crosswalk_zonal.csv"


def _landing_region(names, reg) -> dict:
    """Offshore farm name -> region where its export cable comes ashore (DESNZ's allocation rule), via the REPD
    landing crosswalk (ETYS landing substation); names that match no crosswalk site are left out."""
    x = pd.read_csv(LANDING).dropna(subset=["etys_landing_lon"])
    x["region"] = assign_region(x.etys_landing_lon.values, x.etys_landing_lat.values, reg)
    toks = [set(_tokens(s)) for s in x.site_name]
    out = {}
    for nm in names:
        t = set(_tokens(str(nm).replace("_", " ")))
        score = [len(t & s) for s in toks]
        if t and max(score) > 0:
            out[nm] = x.region.iloc[int(np.argmax(score))]
    return out


def _nonbmu_data(year: int = 2020):
    """Per asset group and GB region: model and observed generation, split into assets with and without BMUs, TWh.

    The same assets, matching and energies as the asset figure (_assets): model = Stage 2 physical dispatch of the
    shared run; observed with BMUs = metered output (B1610) of the matched BMUs, each in its asset's region;
    observed with no BMU = DESNZ regional generation minus that (renewables only; NaN where DESNZ has no series,
    0 for nuclear, which is wholly in the BM). Offshore farms go to the region where their cable comes ashore."""
    a, _, _ = _assets()
    reg = _regions()
    a["region"] = assign_region(a.lon.values, a.lat.values, reg)
    off = a.carrier.eq("wind_offshore")
    land = _landing_region(a.index[off], reg)
    a.loc[off, "region"] = [land.get(k, r) for k, r in zip(a.index[off], a.region[off])]
    m = elexon.tidy_metered()
    m = m[m.time.dt.year.eq(year)]
    met = m.groupby("nationalGridBmUnit").mw.apply(lambda s: s.clip(lower=0).sum()) / 2e6
    sh = [s for s in pd.ExcelFile(DESNZ).sheet_names if s.endswith(str(year))][0]
    d = pd.read_excel(DESNZ, sheet_name=sh, header=None)
    h = d.index[d.iloc[:, 0].astype(str).eq("Region")][0]
    d.columns = [str(c).split(" [")[0] for c in d.iloc[h]]; d = d.iloc[h + 1:].set_index("Region")
    d.index = d.index.astype(str).str.replace("Yorkshire and the Humber", "Yorkshire and Humber")
    other = [i for i in d.index if i.startswith("Other")]
    ps_region = {pre: a.region[a.index.str.startswith(st)].iloc[0] for st, pre in PS_UNITS.items()
                 if a.index.str.startswith(st).any()}
    rows = []
    for title, *_ in ASSET_GROUPS:
        sel = a[a.group.eq(title)]
        bmu_region = {}                                     # each matched BMU once, in its (first) asset's region
        for k, v in sel.bmus[sel.bmu].items():
            for b in filter(None, str(v).split(",")):
                bmu_region.setdefault(b.strip(), sel.at[k, "region"])
        if "PHS" in set(sel.carrier):
            for b in met.index:
                for pre, r in ps_region.items():
                    if b.startswith(pre):
                        bmu_region[b] = r
        bmu_region = pd.Series(bmu_region, dtype=object)
        obs = met.reindex(bmu_region.index).fillna(0.0)
        cols = DESNZ_COLS.get(title)
        des = d[cols].astype(float).sum(axis=1) / 1e3 if cols else None
        for r in [*NORTH_TO_SOUTH, "unallocated"]:
            here = sel.region.isna() if r == "unallocated" else sel.region.eq(r)
            ob = obs[bmu_region.isna() if r == "unallocated" else bmu_region.eq(r)].sum()
            if des is not None:
                total = des[other].sum() if r == "unallocated" else des.get(r, np.nan)
                if title.startswith("Hydro"):
                    total = total + obs[[b for b in obs.index if any(b.startswith(p) for p in PS_UNITS.values())]
                                        ].groupby(bmu_region).sum().get(r, 0.0)
                non = total - ob
            else:
                non = 0.0 if title == "Nuclear" else np.nan
            rows.append(dict(group=title, region=r, obs_bmu=ob, obs_non=non,
                             mod_bmu=sel[sel.bmu & here].twh.sum(), mod_non=sel[~sel.bmu & here].twh.sum()))
    return pd.DataFrame(rows)


PRESENT = 0.05          # TWh: a region counts as represented on a side above this (residuals below are noise)


def fig_nonbmu(out: Path, year: int = 2020):
    from matplotlib.legend_handler import HandlerTuple
    t = _nonbmu_data(year)
    t.to_csv(out / "stage2_fig2_annual_region_validation_regions.csv", index=False)
    colour = {g: c for g, _, _, c in ASSET_GROUPS}
    num = {r: i + 1 for i, r in enumerate(NORTH_TO_SOUTH)}
    groups = [g for g, *_ in ASSET_GROUPS]
    n = len(groups)
    fig = plt.figure(figsize=(11, 2.2 * n + 2.6))
    gs = fig.add_gridspec(n + 1, 3, width_ratios=[1.55, 1.0, 0.75], height_ratios=[1.7] + [1] * n, wspace=0.12,
                          hspace=0.75, left=0.08, right=0.99, top=0.995, bottom=0.07)
    ax = fig.add_subplot(gs[0, 0]); ax.axis("off")
    L = lambda **k: plt.Line2D([], [], ls="", marker="o", ms=6, **k)
    ax.legend([(Patch(facecolor=INK2, edgecolor=INK2), L(mfc=INK2, mec=INK2)),
               (Patch(facecolor="white", edgecolor=INK2, lw=1.2), L(mfc="white", mec=INK2, mew=1.2)),
               Patch(facecolor=INK2, edgecolor=INK2), Patch(facecolor="white", edgecolor=INK2, lw=0.9)],
              ["assets with one or more BMUs", "assets with no BMU (including embedded generation)",
               "region with generation from assets with BMUs", "region with generation from assets with no BMU only"],
              handler_map={tuple: HandlerTuple(ndivide=None, pad=0.6)}, handlelength=3.2, loc="center left",
              frameon=False, fontsize=8.5, bbox_to_anchor=(-0.12, 0.45), labelspacing=0.8)
    hb = gs[0, 1:].get_position(fig)
    sb = gs[1, 1].get_position(fig)                          # align the key map with the scatter column
    ax2 = fig.add_axes([sb.x0, hb.y0 - 0.01, 0.16, hb.height + 0.01]); ax2.set_anchor("W")
    for r, rings in _regions().items():
        for ring in rings:
            ax2.fill(ring[:, 0] * _K, ring[:, 1], facecolor="#eeeeee", edgecolor="white", lw=0.6)
        big = max(rings, key=len)
        xr, yr = big[:, 0] * _K, big[:, 1]
        cr = xr * np.roll(yr, -1) - np.roll(xr, -1) * yr               # area-weighted centroid of the main ring
        cx = ((xr + np.roll(xr, -1)) * cr).sum() / (3 * cr.sum())
        cy = ((yr + np.roll(yr, -1)) * cr).sum() / (3 * cr.sum())
        if r == "Scotland":
            cx, cy = -4.2 * _K, 57.0
        if r == "London":
            cx, cy = cx + 0.25, cy + 0.25
        ax2.text(cx, cy, str(num[r]), fontsize=7, color=INK, ha="center", va="center")
    ax2.set_aspect("equal"); ax2.axis("off")
    half = (len(NORTH_TO_SOUTH) + 1) // 2
    for k, part in enumerate((NORTH_TO_SOUTH[:half], NORTH_TO_SOUTH[half:])):
        fig.text(sb.x0 + 0.15 + 0.14 * k, hb.y0 + hb.height * 0.5, "\n".join(f"{num[r]}  {r}" for r in part),
                 fontsize=7.5, color=INK, va="center", linespacing=1.5)
    reg = t[t.region.ne("unallocated")]
    vals = reg[["obs_non", "mod_non", "obs_bmu", "mod_bmu"]].to_numpy(dtype=float).ravel()
    hi, lo = np.nanmax(vals) * 1.06, min(np.nanmin(vals), 0) * 1.1
    bar_axes, sc_axes = [], []
    tot = t.groupby("group")[["mod_bmu", "mod_non", "obs_bmu", "obs_non"]].sum(min_count=1).fillna(0)
    gtop = float(np.maximum(tot.mod_bmu + tot.mod_non, tot.obs_bmu + tot.obs_non).max())
    for i, grp in enumerate(groups):
        c = colour[grp]
        d = t[t.group.eq(grp)]
        no_obs = d.obs_non.isna().all()
        g = d[["mod_bmu", "mod_non", "obs_bmu", "obs_non"]].sum(min_count=1)
        ax = fig.add_subplot(gs[i + 1, 0]); bar_axes.append(ax)
        for y, (b, nb) in zip([1, 0], [(g.mod_bmu, g.mod_non), (g.obs_bmu, None if no_obs else g.obs_non)]):
            ax.barh(y, b, color=c, height=0.5, lw=0)
            if nb is not None:
                ax.barh(y, nb, left=b, height=0.5, facecolor="white", edgecolor=c, lw=1.2)
            if b > 0.06 * gtop:
                ax.text(b / 2, y, f"{b:.1f}", fontsize=7.5, color="white", ha="center", va="center",
                        fontweight="bold")
            elif b > 0.005 and nb is not None and nb > 0.005:             # too small to hold its label: write it on top
                ax.text(b / 2, y + 0.29, f"{b:.1f}", fontsize=7.5, color=INK, ha="center", va="bottom")
            lab = f"{b + nb:.1f}" if nb is not None else f"{b:.1f}, BMUs only"
            ax.annotate(lab, (b + (nb or 0), y), xytext=(4, 0), textcoords="offset points", fontsize=7.5,
                        color=INK, va="center")
        ax.set_yticks([1, 0], ["model", "observed"]); ax.set_xlabel("GB, TWh", fontsize=8)
        ax.set_xlim(0, gtop * 1.18); ax.set_ylim(-0.45, 1.7)
        ax.set_title(grp.replace("\n", " "), loc="left", fontsize=10.5, color=INK, pad=4, x=-0.12)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.tick_params(labelsize=7.5)
        ax = fig.add_subplot(gs[i + 1, 1]); sc_axes.append(ax)
        r = d[d.region.ne("unallocated")].set_index("region")
        on_b = (r.obs_bmu > PRESENT) | (r.mod_bmu > PRESENT)
        on_n = (r.obs_non.fillna(0) > PRESENT) | (r.mod_non > PRESENT)
        ax.plot([lo, hi], [lo, hi], color=INK, lw=0.6, ls="--", zorder=1)
        ax.scatter(r.obs_bmu[on_b], r.mod_bmu[on_b], s=20, color=c, edgecolor=c, lw=0.8, zorder=3)
        okn = on_n & r.obs_non.notna()
        ax.scatter(r.obs_non[okn], r.mod_non[okn], s=20, facecolor="white", edgecolor=c, lw=1.2, zorder=4)
        ax.set_xlim(lo, hi); ax.set_ylim(lo, hi); ax.set_aspect("equal", adjustable="box"); ax.set_anchor("E")
        ax.set_xlabel("observed, TWh", fontsize=8); ax.set_ylabel("model, TWh", fontsize=8)
        ax.tick_params(labelsize=7.5)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax3 = fig.add_subplot(gs[i + 1, 2])
        for reg_name, rings in _regions().items():
            b_, n_ = bool(on_b.get(reg_name, False)), bool(on_n.get(reg_name, False))
            for ring in rings:
                xy = (ring[:, 0] * _K, ring[:, 1])
                if b_:
                    ax3.fill(*xy, facecolor=c, edgecolor="white", lw=0.4)
                elif n_:
                    ax3.fill(*xy, facecolor="white", edgecolor=c, lw=0.7)
                else:
                    ax3.fill(*xy, facecolor="#f1f1f1", edgecolor="white", lw=0.4)
        ax3.set_xlim(-6.4 * _K, 2.0 * _K); ax3.set_ylim(49.8, 59.2)
        ax3.set_aspect("equal"); ax3.axis("off"); ax3.set_anchor("W")
        ax.apply_aspect(); pos = ax.get_position()              # the map as tall as the scatter plus a margin
        ax3.set_position([pos.x1 + 0.03, pos.y0 - 0.2 * pos.height, 0.3, pos.height * 1.4])
    for axs, title in ((bar_axes, "Annual energy generation by technology"),
                       (sc_axes, "Annual energy generation by technology and region")):
        bb = axs[0].get_position()
        fig.text(bb.x0 - (0.07 if axs is bar_axes else 0.045), bb.y1 + 0.022, title, fontsize=11.5,
                 fontweight="bold", color=INK, va="bottom")
    _caption(fig, "bm",
             f"All values are for {year}. "
             "Observed: (a) for assets with BMUs, ELEXON B1610 settlement-metered output of the BMUs matched to model assets for each region;\n"
             "(b) for assets with no BMU, DESNZ regional generation (consistent with DUKES chapter 6) minus metered output from (a).\n"
             "DESNZ publishes regional series for renewables only, so gas and coal are observed for BMUs only.\n"
             "Offshore wind is allocated to the region where its export cable comes ashore, as DESNZ does. Hydro includes pumped storage.\n"
             f"Regions are shown where either annual modelled or observed generation exceeds {PRESENT} TWh.")
    _save(fig, out, "stage2_fig2_annual_region_validation")
