"""Per-unit thermal efficiencies for PyPSA-GB's historical fleet from the JRC Open Power Plants Database.

PyPSA-GB gives every unit of a carrier the same efficiency (marginal_costs.thermal_efficiency.carrier_defaults:
CCGT 0.49, coal 0.36, ...), so all CCGTs share one cost and the merit order has one step. Its
marginal_costs.thermal_efficiency.unit_file (patch 0006) takes per-unit values; this script writes that file.

Source: JRC-PPDB-OPEN v1.0 (Kanellopoulos et al. 2019, JRC117303; Zenodo 10.5281/zenodo.3574566, CC BY 4.0).
Its `eff` is the net electrical efficiency of each unit, from (in order of preference) the turbine maker's
rating (OEM_derived), 2015/16 generation and CO2 emissions (emissions_*_derived), or plant class and age
(Class_derived). It covers all 91 GB gas units and 41 of 44 coal units, before our 2019+ windows.

Basis: JRC values are net on the lower heating value (maker ratings and the UNFCCC fuel factors it uses);
PyPSA-GB's are gross calorific value (CCGT 0.49). Converted with DUKES' net/gross ratios (Annex A): natural
gas 0.90, coal and oil 0.95.

Matching: each PyPSA-GB thermal generator to the nearest JRC station (units summed, efficiency
capacity-weighted) of the same fuel within MAX_KM whose capacity is within CAPACITY_RATIO of the model's;
stations of one fuel within SITE_KM of each other are also tried as one site (South Humber Bank is two JRC
stations, one DUKES entry). Ties in distance go to the closer capacity. ALIASES name the few stations whose
model coordinates are wrong. Unmatched CCGT and coal take the matched carrier mean (FILL_WITH_MEAN); other
unmatched units keep the carrier default. Every match is written with its distance and
capacities so it can be checked.

Usage (repo root; reads a built network or a wholesale.nc, downloads JRC once into data/reference/):
    uv run python models/pypsa-gb/build_unit_efficiency.py runs/<run>/outputs/<scenario>/resources/market/<scenario>_wholesale.nc ...
(one network per DUKES year modelled: generator names differ between years)
Writes models/pypsa-gb/overlay/config/esm/thermal_unit_efficiency_jrc.csv (generator,efficiency, the
unit_file) and thermal_unit_efficiency_jrc_matches.csv (the audit).
"""
from __future__ import annotations

import argparse
import io
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from esm.observed.elexon import USER_AGENT, data_dir  # noqa: E402

JRC_URL = "https://zenodo.org/api/records/3574566/files/JRC-PPDB-OPEN.ver1.0.zip/content"
OUT_DIR = Path(__file__).resolve().parent / "overlay" / "config" / "esm"
FUEL = {"CCGT": "Fossil Gas", "OCGT": "Fossil Gas", "coal": "Fossil Hard coal", "oil": "Fossil Oil"}
NET_TO_GROSS = {"Fossil Gas": 0.90, "Fossil Hard coal": 0.95, "Fossil Oil": 0.95}
MAX_KM = 3.5
# Stations whose PyPSA-GB coordinates are far from the plant (checked by name against JRC on 2026-12-22):
# Severn Power, Grain CHP and Fellside sit 20-40 km from their JRC site; Damhead Creek 3.2 km from DAMC.
ALIASES = {"Severn Power": "SVRP", "Damhead Creek": "DAMC", "Grain CHP*": "GRAIN", "Grain CHP *": "GRAIN",
           "Fellside CHP*": "FELL", "Fellside CHP *": "FELL"}
# CCGT and coal units JRC cannot match (e.g. VPI Immingham CHP, absent from JRC) take the capacity-weighted mean
# of their matched carrier, so they are not left at a default on another basis.
FILL_WITH_MEAN = ("CCGT", "coal")
SITE_KM = 1.0
CAPACITY_RATIO = (0.6, 1.6)


def jrc_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """JRC units and performance tables, downloaded once to data/reference/jrc_ppdb/1.0/."""
    path = data_dir() / "reference" / "jrc_ppdb" / "1.0" / "JRC-PPDB-OPEN.ver1.0.zip"
    if not path.exists():
        import requests

        r = requests.get(JRC_URL, headers={"User-Agent": USER_AGENT}, timeout=120)
        r.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    with zipfile.ZipFile(path) as z:
        units = pd.read_csv(io.BytesIO(z.read("JRC_OPEN_UNITS.csv")))
        perf = pd.read_csv(io.BytesIO(z.read("JRC_OPEN_PERFORMANCE.csv")))
    return units, perf


def jrc_stations() -> pd.DataFrame:
    units, perf = jrc_tables()
    j = units.merge(perf, on=["eic_p", "eic_g"], how="left")
    j = j[j.country.eq("United Kingdom") & j.type_g.isin(NET_TO_GROSS) & j.eff.notna()]

    def station(x: pd.DataFrame) -> pd.Series:
        return pd.Series({"jrc_MW": x.capacity_g.sum(), "eff_net": np.average(x.eff, weights=x.capacity_g),
                          "lat": x.lat.mean(), "lon": x.lon.mean(), "units": ",".join(sorted(x.name_g.astype(str))),
                          "best_source": ",".join(sorted(set(x.best_source.dropna().astype(str))))})

    st = j.groupby(["name_p", "type_g"]).apply(station, include_groups=False).reset_index()
    sites = []
    for fuel, f in st.groupby("type_g"):          # stations of one fuel on one site, as one candidate more
        for i, r in f.iterrows():
            near = f[_km(r.lat, r.lon, f.lat, f.lon) <= SITE_KM]
            if len(near) > 1 and i == near.index.min():
                sites.append({"name_p": "+".join(near.name_p), "type_g": fuel, "jrc_MW": near.jrc_MW.sum(),
                              "eff_net": np.average(near.eff_net, weights=near.jrc_MW), "lat": near.lat.mean(),
                              "lon": near.lon.mean(), "units": ",".join(near.units),
                              "best_source": ",".join(sorted(set(",".join(near.best_source).split(","))))})
    return pd.concat([st, pd.DataFrame(sites)], ignore_index=True)


def _km(lat, lon, lat2, lon2):
    return 6371 * np.hypot(np.radians(lat2 - lat), np.radians(lon2 - lon) * np.cos(np.radians(lat)))


def model_generators(network: Path) -> pd.DataFrame:
    ds = xr.open_dataset(network)
    g = pd.DataFrame({k: ds[f"generators_{k}"].to_series() for k in ("carrier", "p_nom", "lat", "lon")})
    return g[g.carrier.isin(FUEL)]


def match(gens: pd.DataFrame, stations: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for name, g in gens.iterrows():
        fuel = FUEL[g.carrier]
        c = stations[stations.type_g.eq(fuel)].copy()
        c["km"] = _km(g.lat, g.lon, c.lat, c.lon)
        c = c[c.name_p.eq(ALIASES[name])] if name in ALIASES else c[c.km <= MAX_KM]
        c["ratio"] = c.jrc_MW / g.p_nom
        c = c[c.ratio.between(*CAPACITY_RATIO)]
        row = {"generator": name, "carrier": g.carrier, "model_MW": g.p_nom}
        if len(c):
            c["cap_gap"] = np.log(c.ratio).abs()
            b = c.sort_values(["km", "cap_gap"]).assign(km=lambda x: x.km.round(1)).sort_values(["km", "cap_gap"]).iloc[0]
            row.update(jrc_station=b.name_p, jrc_units=b.units, jrc_MW=b.jrc_MW, km=round(b.km, 2),
                       eff_net_lhv=round(b.eff_net, 4), efficiency=round(b.eff_net * NET_TO_GROSS[fuel], 4),
                       jrc_source=b.best_source)
        rows.append(row)
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("networks", type=Path, nargs="+",
                    help="PyPSA-GB networks (.nc) of the historical fleets to cover (names differ between DUKES years)")
    args = ap.parse_args(argv)
    gens = pd.concat([model_generators(n) for n in args.networks])
    gens = gens[~gens.index.duplicated(keep="last")]
    m = match(gens, jrc_stations())
    for carrier in FILL_WITH_MEAN:
        rows = m.carrier.eq(carrier)
        ok = rows & m.efficiency.notna()
        mean = np.average(m.loc[ok, "efficiency"], weights=m.loc[ok, "model_MW"])
        fill = rows & m.efficiency.isna()
        m.loc[fill, "efficiency"] = round(mean, 4)
        m.loc[fill, "jrc_source"] = "matched_carrier_mean"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    m.to_csv(OUT_DIR / "thermal_unit_efficiency_jrc_matches.csv", index=False)
    ok = m.dropna(subset=["efficiency"])
    ok[["generator", "efficiency"]].to_csv(OUT_DIR / "thermal_unit_efficiency_jrc.csv", index=False)
    jrc = m.jrc_station.notna()
    by = m.assign(matched=jrc, mw_matched=m.model_MW.where(jrc, 0))
    print(by.groupby("carrier").agg(generators=("generator", "size"), matched=("matched", "sum"),
                                    GW=("model_MW", lambda s: s.sum() / 1e3), GW_matched=("mw_matched", lambda s: s.sum() / 1e3)).round(2))
    print(ok.groupby("carrier").efficiency.describe().round(3))


if __name__ == "__main__":
    main()
