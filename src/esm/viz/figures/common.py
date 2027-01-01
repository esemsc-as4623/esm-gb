"""Shared pieces of the validation figures: style, stage icons and captions, BMU matching, model and observed
series, regions and assets. Every model value comes from one run (SHARED: the network study's rung N2q, 2020)."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Polygon

from esm.observed import elexon

ROOT = Path(__file__).resolve().parents[4]


INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


CAT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


NEG, POS, MID = "#257de0", "#ec4647", "#efefef"


plt.rcParams.update({"font.size": 9, "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.titlesize": 10, "axes.titlecolor": INK, "axes.spines.top": False,
                     "axes.spines.right": False, "figure.dpi": 150, "savefig.bbox": "tight"})


def _save(fig, out: Path, name: str):
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / f"{name}.png", dpi=300)
    plt.close(fig)
    print(f">> {out / name}.png")


# ---------------------------------------------------------------------------------------------- fig 2: time step
OBS_C = "#9a9a9a"           # observed in grey


SERIES_CACHE = ROOT / "runs/analysis_egu/fig2_series.parquet"


# Technologies with BM units: model carriers, ELEXON fuel types, row label. Pumped storage is a storage unit in the
# model and is compared as net output (generation minus pumping).
# Order and colours (TECH_C) are those of the asset map, fig_assets.
BM_TECH = {
    "gas": (["CCGT", "OCGT"], ["CCGT", "OCGT"], "Gas turbine"),
    "coal": (["coal"], ["COAL"], "Coal"),
    "nuclear": (["nuclear"], ["NUCLEAR"], "Nuclear"),
    "biomass": (["biomass"], ["BIOMASS"], "Biomass"),
    "hydro": (["large_hydro", "small_hydro"], ["NPSHYD"], "Hydro\n(not pumped)"),
    "ps": (None, ["PS"], "Pumped storage\n(net)"),
    "wind_on": (["wind_onshore"], ["WIND"], "Onshore wind"),
    "wind_off": (["wind_offshore"], ["WIND"], "Offshore wind"),
}


TECH_C = {"gas": CAT[0], "coal": CAT[7], "nuclear": CAT[6], "biomass": CAT[5], "hydro": CAT[2], "ps": CAT[2],
          "wind_on": CAT[3], "wind_off": CAT[1]}


# Model generators whose names differ from the BMU register's station names
BM_OVERRIDES = {"Glanford Brigg": ["BRGG-1"], "Burghfield": ["BURGH-1"], "Chickerell": ["CHICK-1"],
                "VPI Immingham*": ["HUMR-1"], "Centrica Lincs": ["LNCSO-1", "LNCSO-2"], "Dunmaglass Wind Farm": ["DUNGW-1"],
                "European Offshore Wind Deployment Centre EOWDC Aberdeen Bay   Demonstration site": ["ABRBO-1"],
                "Brochloch Rig formerly Windy Standard II": ["WISTW-2"], "Rothes Bio-Plant": [],
                # CAIRW-2 (42 MW) is the 2013 extension; the 50.6 MW farm of 2004 notifies as ROTHW-1, from 2020
                "Rothes Wind Cairn Uish": ["ROTHW-1"], "Rothes Wind Farm Extension II": ["CAIRW-2"],
                "Beatrice Demonstrator": [],       # two turbines beside the 588 MW Beatrice farm, not in its BM units
               
                "A'Chruach Phase 1": ["ACHRW-1"], "Markinch Biomass CHP Plant": ["MARK-1"],
                # SSE hydro cascades: one BMU per cascade, several stations in the model
                "Aigas": ["CAS-BEU01"], "Kilmorack": ["CAS-BEU01"], "Deanie": ["CAS-BEU01"],
                "Luichart": ["CAS-CON01"], "Orrin": ["CAS-CON01"], "Tor_Achilty": ["CAS-CON01"],
                "Glenmoriston": ["CAS-MOR01"], "Ceannacroc": ["CAS-MOR01"], "Livishie": ["CAS-MOR01"],
                "Invergarry": ["CAS-GAR01"], "Lochay": ["CAS-KIL01"], "Cashlie": ["CAS-KIL01"]}


_STOP = set("power station gt chp ccgt ocgt energy plant cogen heat and limited ltd b wind farm windfarm windfarms offshore "
            "onshore extension ext phase the of hydro scheme re repower repowering i ii iii a c generator formerly "
            "previously community site zone demonstration".split())


_GENERIC = set("north south east west black high little great new upper lower mid st hill moor pen".split())


def _tokens(s) -> list[str]:
    import re
    w = re.sub(r"[^a-z]+", " ", str(s).lower()).split()
    return [t.rstrip("s") if len(t) > 4 else t for t in w if t not in _STOP]


def _bm_match(names, bm_units: set[str]) -> dict[str, list[str]]:
    """Model generator -> BM units of the same station: the first two significant words of the name against the
    station names in upstream's BMU crosswalk (one word where the name has one, or for thermal plant, or for a
    wind farm whose first word is not a common one like 'North'), plus BM_OVERRIDES."""
    import re
    cw = pd.read_csv(ROOT / "build/PyPSA-GB/data/generators/power_station_dictionary_bmu_crosswalk.csv")
    cw = cw[cw.national_grid_bmu_id.isin(bm_units)]
    k1: dict[str, set] = {}
    k2: dict[tuple, set] = {}
    for st, b in zip(cw.station_name, cw.national_grid_bmu_id):
        w = _tokens(st)
        if w:
            k1.setdefault(w[0], set()).add(b)
            k2.setdefault(tuple(w[:2]), set()).add(b)
    key = lambda x: re.sub(r"[^a-z]", "", str(x).lower())
    over = {key(k): v for k, v in BM_OVERRIDES.items()}
    out = {}
    for n in names:
        if key(n) in over:
            out[n] = [b for b in over[key(n)] if b in bm_units]
            continue
        w = _tokens(n)
        if not w:
            continue
        hit = k2.get(tuple(w[:2])) or (k1.get(w[0]) if len(w) == 1 or w[0] not in _GENERIC else None)
        if hit:
            out[n] = sorted(hit)
    return {n: v for n, v in out.items() if v}


def _hourly_units(u: pd.DataFrame, units) -> pd.Series:
    s = u[u.nationalGridBmUnit.isin(units)].groupby("time").mw.sum()
    s.index = pd.to_datetime(s.index, utc=True).tz_convert(None)
    return s.resample("h").mean()


STEPS = (1, 2, 3, 4, 6, 12, 24)


DA_CAPTION = ("2020. Model: Stage 1 (day-ahead market, one GB node) of the shared run, at each time step solved. "
              "Observed: physical notifications of the BMUs matched to model assets (their schedule at gate closure, "
              "before balancing),\naveraged to the hour.")


def _bm_sets() -> dict[str, tuple[list[str], list[str]]]:
    """Technology -> (model assets, their BMUs), from the one matching every figure uses (_assets)."""
    a, _, _ = _assets()
    fuel = elexon.bmu_fuels().fuel
    out = {}
    for tech, (cars, fuels, _) in BM_TECH.items():
        if cars is None:                                   # pumped storage: all four stations, net output
            out[tech] = (list(a.index[a.carrier.eq("PHS")]), sorted(fuel.index[fuel.eq("PS")]))
            continue
        sel = a[a.carrier.isin(cars) & a.bmu]
        out[tech] = (list(sel.index), sorted({b for v in sel.bmus for b in filter(None, v.split(","))}))
    return out


def _model_hourly(nc: Path, assets: list[str]) -> pd.Series:
    """Hourly output (MW) of these assets in a solved network; storage units net of pumping."""
    import xarray as xr
    ds = xr.open_dataset(nc)
    t = pd.to_datetime(ds["snapshots_snapshot"].values)
    p = pd.concat([ds["generators_t_p"].to_pandas(), ds["storage_units_t_p"].to_pandas()], axis=1)
    return pd.Series(p[[k for k in assets if k in p.columns]].sum(axis=1).values, index=t)


def _series(years=(2020,), rebuild=False) -> pd.DataFrame:
    """Hourly series for the day-ahead figures: observed ('obs:<tech>_bm', the physical notifications of the matched
    BMUs; 'obs:resid', demand outturn minus metered wind) and Stage 1 of the shared run at each time step that has
    been solved ('s1|<h>:<tech>_bm', the matched model assets)."""
    if SERIES_CACHE.exists() and not rebuild:
        d = pd.read_parquet(SERIES_CACHE)
        if "s1|1:gas_bm" in d.columns:
            return d
    from esm.validation import dispatch_behaviour as db
    sets = _bm_sets()
    obs = db.observed(list(years), benchmark="pn")
    cols = {"obs:resid": obs["resid"]}
    u = pd.concat([elexon.tidy_units("PN"), elexon.tidy_units("PN_WIND")])
    for tech, (_, bmus) in sets.items():
        cols[f"obs:{tech}_bm"] = pd.concat([_hourly_units(u, bmus).loc[str(y)] for y in years]).reindex(obs.index)
    pd.DataFrame([{"tech": t, "bmu": b} for t, (_, bs) in sets.items() for b in bs]).to_csv(
        SERIES_CACHE.with_name("fig2_matched_bmus.csv"), index=False)
    for h in STEPS:
        ncs = [shared_nc("wholesale", y, h) for y in years]
        if any(nc is None for nc in ncs):
            continue
        for tech, (assets, _) in sets.items():
            cols[f"s1|{h}:{tech}_bm"] = pd.concat([_model_hourly(nc, assets) for nc in ncs]).reindex(obs.index)
    df = pd.DataFrame(cols)
    df.to_parquet(SERIES_CACHE)
    return df


def _steps(df) -> tuple[list[str], list[int]]:
    keys = sorted({c.split(":")[0] for c in df.columns if c.startswith("s1|")}, key=lambda k: int(k.split("|")[1]))
    return keys, [int(k.split("|")[1]) for k in keys]


# ---------------------------------------------------------------------------------------------- stage icons
STAGES = [("da", "day-ahead market"), ("bm", "balancing mechanism"), ("cx", "capacity expansion")]


def _icon(ax, stage: str, c=INK, lw=1.6):
    """Simple line icons: a padlock holding '24' (day-ahead: positions locked at gate closure, a day at a time),
    a seesaw (balancing mechanism), a timeline under a clock (capacity expansion)."""
    from matplotlib.patches import Arc, Circle, FancyBboxPatch, Polygon as Poly
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.set_aspect("equal"); ax.axis("off")
    if stage == "da":
        ax.add_patch(Arc((0.5, 0.62), 0.38, 0.5, theta1=0, theta2=180, color=c, lw=lw))
        ax.plot([0.31, 0.31], [0.5, 0.62], color=c, lw=lw); ax.plot([0.69, 0.69], [0.5, 0.62], color=c, lw=lw)
        ax.add_patch(FancyBboxPatch((0.18, 0.06), 0.64, 0.46, boxstyle="round,pad=0,rounding_size=0.08", fc="white",
                                    ec=c, lw=lw))
        ax.text(0.5, 0.29, "24", ha="center", va="center", fontsize=8, fontweight="bold", color=c)
    elif stage == "bm":
        ax.plot([0.06, 0.94], [0.36, 0.6], color=c, lw=lw, solid_capstyle="round")
        ax.add_patch(Poly([[0.5, 0.48], [0.3, 0.14], [0.7, 0.14]], closed=True, fc="none", ec=c, lw=lw,
                          joinstyle="round"))
        ax.add_patch(Circle((0.22, 0.53), 0.12, fc="white", ec=c, lw=lw))
        ax.add_patch(Circle((0.8, 0.7), 0.07, fc="white", ec=c, lw=lw))
    else:
        ax.annotate("", xy=(0.97, 0.22), xytext=(0.04, 0.22),
                    arrowprops=dict(arrowstyle="-|>", color=c, lw=lw, mutation_scale=9))
        for x in (0.14, 0.36, 0.58):
            ax.add_patch(Circle((x, 0.22), 0.07, fc="white", ec=c, lw=lw, zorder=3))
        ax.add_patch(Circle((0.5, 0.68), 0.2, fc="white", ec=c, lw=lw))
        ax.plot([0.5, 0.5, 0.62], [0.8, 0.68, 0.68], color=c, lw=lw * 0.9)


def _caption(fig, stage: str | None, text: str):
    """Below everything drawn so far: the three stage icons (this figure's in ink, the others grey) and the
    caption beside them."""
    fig.canvas.draw()
    W, H = fig.get_size_inches()
    bb = fig.get_tightbbox(fig.canvas.get_renderer())
    top = (bb.y0 - 0.12) / H
    size = 0.42
    for k, (key, label) in enumerate(STAGES):
        on = key == stage
        c = INK if on else "#c8c8c8"
        ax = fig.add_axes([(0.35 + 1.25 * k) / W, top - size / H, size / W, size / H])
        _icon(ax, key, c=c)
        fig.text((0.35 + 1.25 * k + size / 2) / W, top - (size + 0.05) / H, label, fontsize=6.5, color=c,
                 ha="center", va="top", fontweight="bold" if on else "normal")
    fig.text(4.0 / W, top, text, fontsize=7.5, color=INK2, va="top", linespacing=1.4)


ITL = ROOT / "data/reference/ons_itl1/itl1_2021_buc.geojson"


DESNZ = ROOT / "data/reference/desnz_regional/2026-09-29/Regional_generation_GWh_2003-2025.xlsx"


REGION_NAME = {"North East (England)": "North East", "North West (England)": "North West",
               "Yorkshire and The Humber": "Yorkshire and Humber", "East Midlands (England)": "East Midlands",
               "West Midlands (England)": "West Midlands", "East": "East of England", "London": "London",
               "South East (England)": "South East", "South West (England)": "South West", "Wales": "Wales",
               "Scotland": "Scotland"}


NORTH_TO_SOUTH = ["Scotland", "North East", "North West", "Yorkshire and Humber", "East Midlands", "Wales",
                  "West Midlands", "East of England", "London", "South West", "South East"]


def _regions():
    g = json.loads(ITL.read_text())
    reg = {}
    for f in g["features"]:
        name = REGION_NAME.get(f["properties"]["ITL121NM"])
        if not name:
            continue
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        reg[name] = [np.asarray(p[0]) for p in polys]
    return reg


def _inside(pts, ring):
    x, y = pts[:, 0][:, None], pts[:, 1][:, None]
    x1, y1 = ring[:, 0][None, :], ring[:, 1][None, :]
    x2, y2 = np.roll(ring[:, 0], -1)[None, :], np.roll(ring[:, 1], -1)[None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        c = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / np.where(y2 == y1, 1e-12, y2 - y1) + x1)
    return c.sum(1) % 2 == 1


def assign_region(lon, lat, reg) -> np.ndarray:
    """ITL1 region of each point; points at sea (offshore wind) take the region with the nearest coast vertex."""
    pts = np.c_[lon, lat]
    out = np.full(len(pts), None, dtype=object)
    for name, rings in reg.items():
        hit = np.zeros(len(pts), bool)
        for r in rings:
            hit |= _inside(pts, r)
        out[hit & (out == None)] = name  # noqa: E711
    miss = np.where(out == None)[0]  # noqa: E711
    if len(miss):
        names = list(reg)
        verts = [np.vstack(reg[n]) for n in names]
        scale = np.array([np.cos(np.radians(55)), 1.0])
        for i in miss:
            d = [(((v - pts[i]) * scale) ** 2).sum(1).min() for v in verts]
            out[i] = names[int(np.argmin(d))]
    return out


# ---------------------------------------------------------------------------------------------- assets
# Every figure takes the model from one run: the network study's rung N2q, 2020 (the kept day-ahead formulation, D1,
# with upstream's embedded-wind fix, on the 2020 zonal network with B6 and SSE-SP limits at quarterly medians).
# Day-ahead figures read its Stage 1 (compared with physical notifications), balancing-mechanism figures its Stage 2
# (compared with metered output). Its time-step ladder (2 to 24 h, Stage 1 only) is run with
# workflows/network_zonal.pbs NETWORK_STEPS.
SHARED = "Network_{year}_N2q_links2020_neso_quarterly_{h}h"


def shared_nc(stage: str = "wholesale", year: int = 2020, h: int = 1) -> Path | None:
    """The shared run's solved network of a stage ('wholesale' = Stage 1, 'balancing' = Stage 2), latest run first."""
    name = SHARED.format(year=year, h=h)
    hits = sorted(ROOT.glob(f"runs/*network_zonal*/outputs/{name}/resources/market/{name}_{stage}.nc"))
    return hits[-1] if hits else None


ASSET_NC = shared_nc("wholesale")


ASSET_NC_BM = shared_nc("balancing")


# panel: (title, model carriers, ELEXON fuel types of the matching BMUs, colour)
ASSET_GROUPS = [
    ("Gas turbines", ["CCGT", "OCGT"], ["CCGT", "OCGT"], TECH_C["gas"]),
    ("Coal and oil", ["coal", "oil"], ["COAL", "OIL"], TECH_C["coal"]),
    ("Nuclear", ["nuclear"], ["NUCLEAR"], TECH_C["nuclear"]),
    ("Biomass, waste\nand biogas", ["biomass", "waste_to_energy", "advanced_biofuel", "biogas", "landfill_gas",
                                    "sewage_gas"], ["BIOMASS", "OTHER"], TECH_C["biomass"]),
    ("Hydro and\npumped storage", ["large_hydro", "small_hydro", "PHS"], ["NPSHYD", "PS"], TECH_C["hydro"]),
    ("Onshore wind", ["wind_onshore", "embedded_wind"], ["WIND"], TECH_C["wind_on"]),
    ("Offshore wind", ["wind_offshore"], ["WIND"], TECH_C["wind_off"]),
    ("Solar", ["solar_pv", "embedded_solar"], ["OTHER"], CAT[4]),
]


_K = np.cos(np.radians(55))                      # lon scaling for an equal-area-ish look at GB latitudes


# location errors in the model's input data, fixed upstream; runs made before the patch carry the old place
LOCATION_FIXES = {"Tummel": (56.7064, -4.0212)}        # patch 0013: DUKES put it beside Glenlee
BMU_LOCATION_FIXES = {"FDUNT-1": (52.52, -1.79)}       # Fort Dunlop, Birmingham: the crosswalk puts it at Fawley


def _assets():
    """Copies of _assets_once(), which is computed once per process."""
    a, obs, missing = _assets_once()
    return a.copy(), obs.copy(), missing.copy()


@__import__("functools").cache
def _assets_once():
    """Model assets (2020 fleet) with location, capacity, 2020 model energy, group and BMU status; the observed
    2020 energy of the matched BMUs per group; and BMUs that generated in 2020 with no model counterpart (no
    lat/lon where the location is unknown)."""
    import xarray as xr
    ds = xr.open_dataset(ASSET_NC)
    g = pd.DataFrame({k: ds[f"generators_{k}"].to_series() for k in ("carrier", "p_nom", "lat", "lon", "bus")})
    su = pd.DataFrame({k: ds[f"storage_units_{k}"].to_series() for k in ("carrier", "p_nom", "lat", "lon", "bus")})
    su = su[su.carrier.eq("Pumped Storage Hydroelectricity")].assign(carrier="PHS")
    a = pd.concat([g, su])
    a["twh_s1"] = _stage_twh(ASSET_NC).reindex(a.index).fillna(0.0)       # Stage 1, day-ahead market
    a["twh"] = _stage_twh(ASSET_NC_BM).reindex(a.index).fillna(0.0)       # Stage 2, physical dispatch
    for n, (lat, lon) in LOCATION_FIXES.items():
        if n in a.index:
            a.loc[n, ["lat", "lon"]] = lat, lon
    agg = a.lat.isna() & a.carrier.str.startswith("embedded")          # zonal aggregates, at the zone centroid
    from esm.observed.balancing import ZONES                           # (bus x/y are OSGB metres)
    cen = {}
    for f in json.loads(ZONES.read_text())["features"]:
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        cen[f["properties"]["Name_1"]] = np.asarray(max((p[0] for p in polys), key=len)).mean(0)
    a.loc[agg, "lon"] = a.loc[agg, "bus"].map(lambda z: cen[z][0]); a.loc[agg, "lat"] = a.loc[agg, "bus"].map(lambda z: cen[z][1])
    a["zonal"] = agg
    # observed: settlement-metered output (B1610), the physical record; BMUs are matched on metered or notified
    # output in 2020, since B1610 misses a few BMUs that notified (their metered energy counts as zero)
    u = elexon.tidy_metered()
    u = u[u.time.dt.year.eq(2020)]
    pn = pd.concat([elexon.tidy_units("PN"), elexon.tidy_units("PN_WIND")])
    pn = pn[pn.time.dt.year.eq(2020)]
    e = u.groupby("nationalGridBmUnit").mw.apply(lambda s: s.clip(lower=0).sum()) / 2e6   # generation only
    e_pn = pn.groupby("nationalGridBmUnit").mw.apply(lambda s: s.clip(lower=0).sum()) / 2e6
    peak = u.groupby("nationalGridBmUnit").mw.max() / 1e3
    fuel = elexon.bmu_fuels().fuel
    live = set(e.index[e.gt(0)]) | set(e_pn.index[e_pn.gt(0)])
    a["group"], a["bmu"], a["bmus"] = None, False, ""
    used, obs = set(), {}
    for title, cars, fuels, _ in ASSET_GROUPS:
        sel = a.carrier.isin(cars)
        a.loc[sel, "group"] = title
        bm = {b for b in fuel.index[fuel.isin(fuels)] if b in live}
        mine = set()
        if "PHS" in cars:                          # pumped storage: all four stations have BMUs
            a.loc[sel & a.carrier.eq("PHS"), "bmu"] = True
            mine |= set(fuel[fuel.eq("PS")].index)
        m = _bm_match(a.index[sel & ~a.zonal & a.carrier.ne("PHS")], bm)
        a.loc[list(m), "bmu"] = True
        for k, v in m.items():
            a.at[k, "bmus"] = ",".join(v)
        mine |= set(sum(m.values(), []))
        obs[title] = e.reindex(sorted(mine)).fillna(0).sum()
        used |= mine
    a = a[a.group.notna() & a.lat.notna()]
    # share of each asset registered in the BM: generation capacity of its matched BMUs (ELEXON BMU register),
    # a BMU shared by several assets (hydro cascades) split in proportion to their installed capacity
    import gzip
    reg = json.load(gzip.open(sorted(ROOT.glob("data/observed/elexon_bmrs/*/REF_BMU/bmunits_all.json.gz"))[-1]))
    cap = {r["nationalGridBmUnit"]: float(r["generationCapacity"] or 0) for r in reg}
    pairs = [(k, b) for k, v in a.bmus.items() if v for b in v.split(",")]
    owners = pd.DataFrame(pairs, columns=["asset", "bmu"])
    owners["p_nom"] = a.p_nom.reindex(owners.asset).values
    owners["w"] = owners.p_nom / owners.groupby("bmu").p_nom.transform("sum")
    # the register is today's: BMUs of assets closed since 2020 (Ratcliffe, Hinkley Point B) carry 0 there, so
    # their peak 2020 output stands in
    bcap = owners.bmu.map(cap).fillna(0)
    owners["from_peak"] = bcap.le(0)
    bcap = bcap.where(bcap > 0, owners.bmu.map(peak * 1e3).fillna(0))
    owners["mw"] = bcap * owners.w
    a["bm_mw"] = owners.groupby("asset").mw.sum().reindex(a.index).fillna(0)
    a.loc[a.carrier.eq("PHS"), "bm_mw"] = a.p_nom          # all four pumped storage assets are wholly BMUs
    a["bm_share"] = (a.bm_mw / a.p_nom).clip(0, 1).where(a.bmu, 0.0)
    a["bm_from_peak"] = owners.groupby("asset").from_peak.any().reindex(a.index).fillna(False).astype(bool)
    # simultaneous 2020 peak of each such asset's BMUs (the lower bound on their capacity), shown in the bubbles
    hh = u.pivot_table(index="time", columns="nationalGridBmUnit", values="mw", aggfunc="sum")
    a["bm_peak_mw"] = np.nan
    for k in a.index[a.bm_from_peak]:
        cols = [b for b in a.at[k, "bmus"].split(",") if b in hh]
        a.at[k, "bm_peak_mw"] = hh[cols].sum(axis=1).max()
    cw = pd.read_csv(ROOT / "build/PyPSA-GB/data/generators/power_station_dictionary_bmu_crosswalk.csv")
    cw["national_grid_bmu_id"] = cw.national_grid_bmu_id.fillna(cw.bmu_id.str.replace(r"^[TEM]_", "", regex=True))
    cw = cw.dropna(subset=["latitude"]).drop_duplicates("national_grid_bmu_id").set_index("national_grid_bmu_id")
    miss = [b for b in e.index[e.gt(0.01)] if b not in used and fuel.get(b) not in (None, "OTHER")]
    cw = cw.reindex(miss)
    plant_type = cw.plant_type.fillna({"TMNCW-1": "onshore", "SWBKW-1": "onshore"})      # not in the crosswalk
    missing = pd.DataFrame({"lat": cw.latitude.values, "lon": cw.longitude.values,
                            "fuel": [fuel[b] for b in miss], "plant_type": plant_type.values,
                            "peak_gw": peak[miss].values, "twh": e[miss].values}, index=pd.Index(miss, name="bmu"))
    for b, (lat, lon) in BMU_LOCATION_FIXES.items():
        if b in missing.index:
            missing.loc[b, ["lat", "lon"]] = lat, lon
    return a, pd.Series(obs), missing


def _gb_outline(ax, east=3.0):
    reg = _regions()
    for rings in reg.values():
        for r in rings:
            ax.add_patch(Polygon(r * [_K, 1], closed=True, facecolor="#f4f4f4", edgecolor="white", lw=0.6, zorder=0))
    ax.set_xlim(-8.2 * _K, east * _K); ax.set_ylim(49.8, 60.9)  # includes Orkney and Shetland
    ax.set_aspect("equal"); ax.axis("off")


def _size(mw, smax=170.0, mwmax=2400.0):
    return smax * np.clip(np.asarray(mw, float) / mwmax, 0, 1) + 1.5


ZONES = ROOT / "build/PyPSA-GB/data/network/zonal/zones.geojson"


def _zone_outlines(ax):
    """Outlines of the zonal network's 20 zones (the polygons of its buses; offshore hub polygons left out)."""
    buses = set(pd.read_csv(ROOT / "build/PyPSA-GB/data/network/zonal/buses.csv").iloc[:, 0])
    for f in json.loads(ZONES.read_text())["features"]:
        if f["properties"]["Name_1"] not in buses:
            continue
        geom = f["geometry"]
        for poly in (geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]):
            ring = np.asarray(poly[0])
            ax.plot(ring[:, 0] * _K, ring[:, 1], color=INK2, lw=0.5, zorder=1.5)


SCOTEX_C, SSESP_C = "#c0392b", "#7b3fa0"


PS_UNITS = {"Dinorwig": "DINO-", "Ffestiniog": "FFES-", "Cruachan": "CRUA-", "Foyers": "FOYE-"}


def _stage_twh(nc: Path) -> pd.Series:
    """2020 generation (TWh, output only) of every generator and pumped-storage unit in a solved network."""
    import xarray as xr
    ds = xr.open_dataset(nc)
    g = ds["generators_t_p"].to_pandas().clip(lower=0).sum() / 1e6
    su = ds["storage_units_t_p"].to_pandas().clip(lower=0).sum() / 1e6
    return pd.concat([g, su])
