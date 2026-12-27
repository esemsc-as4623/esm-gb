"""Observed balancing-mechanism volumes per BM unit, from ELEXON physical notifications and acceptances.

    esm-balancing 2020 --out runs/analysis_network/observed_2020

For each BM unit and half-hour, the accepted level is the level of the last bid-offer acceptance (BOALF) in force,
time-weighted over the half-hour; the physical notification (PN) is the unit's schedule at gate closure. Then

    turned down = max(PN - accepted, 0)      (bids: wind curtailment, thermal turned down)
    turned up   = max(accepted - PN, 0)      (offers)

counted only in half-hours with an acceptance in force. This is the instructed volume, not metered output: it
separates what the system operator asked for from forecast error and imbalance. Metered output (B1610) is kept
alongside as a check (PN - metered in accepted half-hours agrees with PN - accepted to within 1% for wind in 2020).

Units are placed in zones of the Zonal model from upstream's BMU crosswalk coordinates
(build/PyPSA-GB/data/generators/power_station_dictionary_bmu_crosswalk.csv) and the zone polygons.

The unit list comes from the current ELEXON register (REF_BMU), so units renamed or retired since are missing:
wind curtailment comes out about 20% below REF's totals in 2020 (2.93 against 3.70 TWh), and Scotland within a few
percent of NESO's (FOI/25/101).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from esm.observed import elexon

ROOT = Path(__file__).resolve().parents[3]
CROSSWALK = ROOT / "build/PyPSA-GB/data/generators/power_station_dictionary_bmu_crosswalk.csv"
ZONES = ROOT / "build/PyPSA-GB/data/network/zonal/zones.geojson"
SCOTLAND = {"Z1_1", "Z1_2", "Z1_3", "Z1_4", "Z2", "Z3", "Z4", "Z5", "Z6"}


# ---------------------------------------------------------------------------------------------- zones

def _rings(geom: dict) -> list[np.ndarray]:
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return [np.asarray(p[0], float) for p in polys]


def _inside(pts: np.ndarray, ring: np.ndarray) -> np.ndarray:
    x, y = pts[:, 0][:, None], pts[:, 1][:, None]
    x1, y1 = ring[:, 0][None, :], ring[:, 1][None, :]
    x2, y2 = np.roll(ring[:, 0], -1)[None, :], np.roll(ring[:, 1], -1)[None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        c = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / np.where(y2 == y1, 1e-12, y2 - y1) + x1)
    return c.sum(1) % 2 == 1


def assign_zones(lon, lat) -> np.ndarray:
    """Zone of the Zonal model for each point; points at sea take the land zone with the nearest boundary vertex."""
    g = json.loads(ZONES.read_text())
    zones: dict[str, list[np.ndarray]] = {}
    for f in g["features"]:
        zones.setdefault(f["properties"]["Name_1"], []).extend(_rings(f["geometry"]))
    pts = np.c_[np.asarray(lon, float), np.asarray(lat, float)]     # the polygons are in lon/lat
    land = [z for z in zones if z.startswith("Z")]
    out = np.full(len(pts), None, dtype=object)
    for z in land:
        hit = np.zeros(len(pts), bool)
        for r in zones[z]:
            hit |= _inside(pts, r)
        out[hit & (out == None)] = z  # noqa: E711
    miss = np.where(out == None)[0]  # noqa: E711
    if len(miss):
        verts = [np.vstack(zones[z]) for z in land]
        for i in miss:
            d = [((((v - pts[i]) * [np.cos(np.radians(pts[i, 1])), 1.0]) ** 2).sum(1).min()) for v in verts]
            out[i] = land[int(np.argmin(d))]
    return out


def unit_locations(version: str | None = None) -> pd.DataFrame:
    """BM units with coordinates (upstream crosswalk), zone, nation and fuel."""
    cw = pd.read_csv(CROSSWALK).dropna(subset=["latitude", "longitude", "national_grid_bmu_id"])
    cw = cw.drop_duplicates("national_grid_bmu_id").set_index("national_grid_bmu_id")
    loc = cw[["latitude", "longitude", "plant_type", "station_name"]].copy()
    loc["zone"] = assign_zones(loc.longitude.values, loc.latitude.values)
    loc["nation"] = np.where(loc.zone.isin(SCOTLAND), "Scotland", "England & Wales")
    loc["fuel"] = loc.index.map(elexon.bmu_fuels(version).fuel)
    loc.index.name = "nationalGridBmUnit"
    return loc


# ---------------------------------------------------------------------------------------------- volumes

def accepted_levels(dataset: str, version: str | None = None) -> pd.DataFrame:
    """Accepted MW per unit and half-hour: the last acceptance in force for each segment, time-weighted."""
    b = elexon.load_raw(dataset, version)
    b = b.sort_values("acceptanceNumber").drop_duplicates(["nationalGridBmUnit", "timeFrom"], keep="last")
    return elexon._segment_mean(b).rename(columns={"mw": "accepted"})


def unit_volumes(year: int, kind: str = "wind", version: str | None = None) -> pd.DataFrame:
    """Half-hourly PN, accepted level, metered output and instructed volumes for wind or thermal BM units."""
    pn_ds, boa_ds = ("PN_WIND", "BOALF_WIND") if kind == "wind" else ("PN", "BOALF")
    pn = elexon.tidy_units(pn_ds, version).rename(columns={"mw": "pn"})[["nationalGridBmUnit", "time", "pn"]]
    pn = pn[pn.time.dt.year.eq(year)]
    boa = accepted_levels(boa_ds, version)
    boa = boa[boa.time.dt.year.eq(year)]
    met = elexon.tidy_metered(version)
    met = met[met.time.dt.year.eq(year)].rename(columns={"mw": "metered"})[["nationalGridBmUnit", "time", "metered"]]
    d = pn.merge(boa, on=["nationalGridBmUnit", "time"], how="left").merge(met, on=["nationalGridBmUnit", "time"], how="left")
    acc = d.accepted.notna()
    d["down"] = np.where(acc, (d.pn - d.accepted).clip(lower=0), 0.0)
    d["up"] = np.where(acc, (d.accepted - d.pn).clip(lower=0), 0.0)
    return d


def summarise(d: pd.DataFrame, loc: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """TWh per unit, per zone and fuel, and per nation and month."""
    d = d.join(loc[["zone", "nation", "fuel", "plant_type"]], on="nationalGridBmUnit")
    d["zone"] = d.zone.fillna("unlocated"); d["nation"] = d.nation.fillna("unlocated")
    twh = lambda x: x.sum() / 2e6  # MW per half-hour -> TWh
    cols = ["pn", "metered", "down", "up"]
    by_unit = d.groupby("nationalGridBmUnit")[cols].agg(twh).join(loc)
    by_zone = d.groupby(["zone", "fuel"], dropna=False)[cols].agg(twh)
    by_month = d.groupby([d.time.dt.month.rename("month"), "nation"])[["down", "up"]].agg(twh).unstack()
    return {"by_unit": by_unit, "by_zone_fuel": by_zone, "by_nation_month": by_month}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("year", type=int)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--kind", choices=["wind", "thermal", "both"], default="both")
    ap.add_argument("--version", default=None)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    loc = unit_locations(a.version)
    for kind in (["wind", "thermal"] if a.kind == "both" else [a.kind]):
        tabs = summarise(unit_volumes(a.year, kind, a.version), loc)
        for name, t in tabs.items():
            t.to_csv(a.out / f"{kind}_{name}.csv")
        bn = tabs["by_unit"].groupby(["nation", "fuel"], dropna=False)[["pn", "metered", "down", "up"]].sum()
        print(f">> {a.year} {kind}: TWh by nation and fuel\n{bn.round(2)}")


if __name__ == "__main__":
    main()
