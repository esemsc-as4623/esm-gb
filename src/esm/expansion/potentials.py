"""Zonal renewable potentials by land eligibility, following PyPSA-Eur (expansion/DESIGN.md §8).

Method and settings are PyPSA-Eur's (config.default.yaml 'renewable', scripts/determine_availability_matrix.py,
read 2026-12-29), applied to the PyPSA-GB zonal regions:
  p_nom_max = capacity_per_sqkm x eligible area, eligible = region minus exclusions, on an atlite
  ExclusionContainer (EPSG:3035).
One substitution, chosen by the user: protected sites are JNCC's UK National Site Network boundaries
(SACs, onshore GB; SPAs, GB including offshore; SACs with marine components, UK waters), not the EEA
Natura 2000 raster, which no longer carries UK sites after 2020. These are the UK's former Natura 2000 sites.

Offshore is also computed without the protected-site layer (p_nom_max_mw_without_protected): large marine
SACs and SPAs for mobile species (e.g. Southern North Sea SAC, harbour porpoise) hold consented wind farms
in UK practice, so the default exclusion may be too strict offshore.

Regions: onshore = the 20 land zones of PyPSA-GB's zones.geojson. Offshore = the British EEZ (Marine
Regions v12, 200 NM zone; the UK/Denmark joint regime area is left out) minus land, split into Voronoi cells
of the zonal buses, as PyPSA-Eur builds offshore regions. Waters off Northern Ireland fall to the nearest
GB zone (a known simplification).

Data (gitignored, data/external/potentials/): PyPSA-Eur's archived CORINE (CLC 2006 v18.5, 250 m), GEBCO
2014, World EEZ v12, World Bank ship density v5; JNCC boundaries of 2026-03-31 (SAC, SPA) and 2024-12-13
(marine SACs). See SOURCES below.

usage: PYTHONPATH=src models/pypsa-gb/.venv/bin/python -m esm.expansion.potentials [--out expansion/potentials.csv]
(local data preparation, no solve; ~10 min)
"""
from __future__ import annotations

import argparse
import functools
import logging
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import MultiPoint
from shapely.ops import unary_union, voronoi_diagram

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "data/external/potentials"
ZONAL = ROOT / "build/PyPSA-GB/data/network/zonal"
FILES = {
    "corine": D / "corine/corine/g250_clc06_V18_5.tif",
    "gebco": D / "gebco/GEBCO_2014_2D.nc",
    "ship": D / "ship/shipdensity_global.tif",
    "eez": D / "eez/World_EEZ_v12_20231025_LR/eez_v12_lowres.shp",
    "sac": D / "jncc_sac/GB_SAC_OSGB36_20260331.shp",
    "spa": D / "jncc_spa/GB_SPA_OSGB36_20260331.shp",
    "sac_marine": D / "jncc_sac_marine/c20241213_UKSACswithMarineComponents_WGS84.shp",
}
SOURCES = {
    "method": "PyPSA-Eur config.default.yaml renewable: + scripts/determine_availability_matrix.py (master, 2026-12-29)",
    "corine": "https://data.pypsa.org/workflows/eur/corine/v18_5/corine.zip",
    "gebco": "https://data.pypsa.org/workflows/eur/gebco/2014/GEBCO_2014_2D.nc",
    "ship": "https://data.pypsa.org/workflows/eur/ship_raster/v5/shipdensity_global.zip",
    "eez": "https://data.pypsa.org/workflows/eur/eez/v12_20231025/World_EEZ_v12_20231025_LR.zip",
    "protected": "JNCC Resource Hub: GB SACs (52b4e00d…), GB SPAs incl. offshore (20dbc9b4…), UK SACs with marine "
                 "components (598a60db…)",
}
ONWIND_CODES = list(range(12, 30)) + [31, 32]
SOLAR_CODES = list(range(1, 21)) + [26, 31, 32]
# technology: PyPSA-Eur settings (onwind, offwind-ac/-dc merged as fixed-bottom, offwind-float, solar)
TECH = {
    "wind_onshore": dict(region="onshore", cap=3.0, res=100, corine=ONWIND_CODES, distance=1000.0,
                         distance_codes=[1, 2, 3, 4, 5, 6], eur="onwind"),
    "wind_offshore": dict(region="offshore", cap=2.0, res=200, ship=400, max_depth=60.0, eur="offwind-ac + offwind-dc"),
    "wind_offshore_floating": dict(region="offshore", cap=2.0, res=200, ship=400, max_depth=1000.0, min_depth=60.0,
                                   eur="offwind-float"),
    "solar_pv": dict(region="onshore", cap=5.1, res=100, corine=SOLAR_CODES, eur="solar"),
}
log = logging.getLogger("potentials")


def regions():
    z = gpd.read_file(ZONAL / "zones.geojson").rename(columns={"Name_1": "zone"})
    buses = pd.read_csv(ZONAL / "buses.csv")
    land = z[z.zone.isin(buses.name)].set_index("zone").to_crs(3035)
    gb = unary_union(land.geometry.buffer(0))
    eez = gpd.read_file(FILES["eez"])
    eez = eez[(eez.ISO_TER1 == "GBR") & (eez.POL_TYPE == "200NM")].to_crs(3035)
    sea = unary_union(eez.geometry).difference(gb)
    pts = gpd.GeoSeries(gpd.points_from_xy(buses.x, buses.y), crs=4326, index=buses.name).to_crs(3035)
    cells = voronoi_diagram(MultiPoint(list(pts)), envelope=sea.envelope.buffer(1e6))
    off = {}
    for c in cells.geoms:
        bus = pts.index[[c.contains(p) for p in pts]][0]
        g = c.intersection(sea)
        if not g.is_empty:
            off[bus] = g
    off = gpd.GeoDataFrame(geometry=gpd.GeoSeries(off, crs=3035))
    return land[["geometry"]], off, gpd.GeoDataFrame(geometry=[gb], crs=3035)


def protected():
    parts = [gpd.read_file(FILES[k]).to_crs(3035)[["geometry"]] for k in ("sac", "spa", "sac_marine")]
    return pd.concat(parts, ignore_index=True)


def excluder_for(spec, prot, gb_shape, natura=True):
    import atlite
    ex = atlite.ExclusionContainer(crs=3035, res=spec["res"])
    if natura:
        ex.add_geometry(prot)                                                 # natura: true
    if spec.get("corine"):
        ex.add_raster(str(FILES["corine"]), codes=spec["corine"], invert=True, crs=3035)
        if spec.get("distance"):
            ex.add_raster(str(FILES["corine"]), codes=spec["distance_codes"], buffer=spec["distance"], crs=3035)
    if spec.get("ship"):
        thr = spec["ship"] * 8760 * 6       # PyPSA-Eur: 6 years of hourly data
        ex.add_raster(str(FILES["ship"]), codes=functools.partial(np.less, thr), crs=4326, allow_no_overlap=True)
    if spec.get("max_depth"):
        ex.add_raster(str(FILES["gebco"]), codes=functools.partial(np.greater, -spec["max_depth"]), crs=4326,
                      nodata=-1000)
    if spec.get("min_depth"):
        ex.add_raster(str(FILES["gebco"]), codes=functools.partial(np.greater, -spec["min_depth"]), crs=4326,
                      nodata=-1000, invert=True)
    return ex


def eligible_km2(geom, ex) -> tuple[float, float]:
    from atlite.gis import shape_availability
    masked, transform = shape_availability(gpd.GeoSeries([geom], crs=3035), ex)
    px = abs(transform.a * transform.e) / 1e6
    return float(masked.sum() * px), float(geom.area / 1e6)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "expansion/potentials.csv")
    ap.add_argument("--tech", nargs="*", default=list(TECH))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    land, off, gb = regions()
    prot = protected()
    log.info("regions: %d onshore, %d offshore; %d protected sites", len(land), len(off), len(prot))
    rows = []
    for tech in a.tech:
        spec = TECH[tech]
        ex = excluder_for(spec, prot, gb)
        reg = land if spec["region"] == "onshore" else off
        ex0 = excluder_for(spec, prot, gb, natura=False) if spec["region"] == "offshore" else None
        for bus, geom in reg.geometry.items():
            el, area = eligible_km2(geom, ex)
            el0 = eligible_km2(geom, ex0)[0] if ex0 is not None else np.nan
            rows.append(dict(bus=bus, carrier=tech, region_km2=round(area, 1), eligible_km2=round(el, 1),
                             eligible_share=round(el / area, 4) if area else 0.0, mw_per_km2=spec["cap"],
                             p_nom_max_mw=round(el * spec["cap"], 1),
                             p_nom_max_mw_without_protected=round(el0 * spec["cap"], 1), pypsa_eur=spec["eur"]))
            log.info("%s %s: %.0f of %.0f km2 -> %.1f GW", tech, bus, el, area, el * spec["cap"] / 1e3)
    t = pd.DataFrame(rows)
    head = "".join(f"# {k}: {v}\n" for k, v in SOURCES.items())
    a.out.write_text("# Zonal potentials (esm.expansion.potentials), PyPSA-Eur land eligibility with JNCC sites.\n"
                     + head + t.to_csv(index=False))
    print((t.groupby("carrier")[["p_nom_max_mw", "p_nom_max_mw_without_protected"]].sum() / 1e3).round(1))


if __name__ == "__main__":
    main()
