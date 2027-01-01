"""Write the zonal copies of upstream's CP30 2030 station schedules, and the reference sites that place a future
build's transmission-connected ("Direct") thermal capacity on the zonal network.

1. Station schedules. Upstream's CP30 schedules (data/market/CP30/: nuclear, CCS biomass, biomass, gas, committed
   overlay) name ETYS substations (SIZE41, DRAX41, ...). The zonal network has only zone buses, and upstream's
   integrate_thermal_generators rejects schedule rows whose bus is absent before any placement by coordinates
   runs. Each row's bus becomes the zone containing the plant's coordinates (nearest onshore zone if outside
   every polygon); the ETYS bus is kept in etys_bus. Nothing else changes.
2. Reference sites (fleet.direct_reference_sites, patch 0016). A future build has no existing plants, so
   upstream's "historical pattern" for spreading FES Direct capacity within a licence area is empty; on the
   zonal network (links, no lines) its bus-degree fallback is empty too, and capacity is spread evenly over
   the area's zones (e.g. nuclear 420 MW in each of 12 zones in FES 2035). The reference sites are the named
   CP30 2030 fleet per carrier, so Direct capacity is weighted by where that carrier's plants are in 2030:
   nuclear from the nuclear schedule, CCGT / OCGT / gas engines from the gas schedule, biomass from the
   biomass schedule, CHP from the gas schedule's CCGTs (most CHP is gas-fired), oil from the DUKES 2020
   gas-oil plants. A within-area pattern only: FES fixes each licence area's total.

Usage (from the repo root; the model's venv has geopandas):
    uv run --project models/pypsa-gb python models/pypsa-gb/build_zonal_schedules.py
"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
UP = ROOT / "build/PyPSA-GB"
OUT = Path(__file__).resolve().parent / "overlay/config/esm"
ZONES = UP / "data/network/zonal/zones.geojson"
OFFSHORE = {"DOGGER_BANK", "EAST_ANGLIA", "HORNSEA"}          # offshore hub polygons, not zone buses
SCHEDULES = {                                                 # upstream file -> overlay file
    "nuclear_station_schedule_2030.csv": "cp30_nuclear_station_schedule_2030_zonal.csv",
    "ccs_biomass_station_schedule_2030.csv": "cp30_ccs_biomass_station_schedule_2030_zonal.csv",
    "biomass_station_schedule_2030.csv": "cp30_biomass_station_schedule_2030_zonal.csv",
    "gas_station_schedule_2030.csv": "cp30_gas_station_schedule_2030_zonal.csv",
    "committed_overlay_2030.csv": "cp30_committed_overlay_2030_zonal.csv",
}
# 'residual' capacities, as the schedules' notes derive them (reference weights only; the schedules keep 'residual')
RESIDUAL_MW = {"Hinkley Point C": 2317.0}      # CP30 ES1 FFR 2030 nuclear 3,515 MW minus Sizewell B 1,198 MW


def _zones() -> gpd.GeoDataFrame:
    z = gpd.read_file(ZONES)
    return z[~z.Name_1.isin(OFFSHORE)].rename(columns={"Name_1": "zone"})[["zone", "geometry"]].to_crs(27700)


def zone_of(lat, lon, zones: gpd.GeoDataFrame) -> tuple[pd.Series, pd.Series]:
    """Zone containing each point, else the nearest zone; and the distance to it in km (0 inside)."""
    pts = gpd.GeoDataFrame(geometry=gpd.points_from_xy(lon, lat), crs=4326).to_crs(27700)
    j = gpd.sjoin_nearest(pts, zones, how="left", distance_col="d_m")
    j = j[~j.index.duplicated()]
    return j.zone, (j.d_m / 1e3).round(1)


def schedules(zones) -> dict[str, pd.DataFrame]:
    out = {}
    for src, dst in SCHEDULES.items():
        d = pd.read_csv(UP / "data/market/CP30" / src)
        zone, km = zone_of(d.lat, d.lon, zones)
        d.insert(d.columns.get_loc("bus") + 1, "etys_bus", d.bus)
        d["bus"] = zone.to_numpy()
        note = [f"zonal: ETYS bus {e} mapped to the zone containing the plant"
                + (f" (outside every zone polygon; nearest zone, {k} km)" if k > 0 else "")
                for e, k in zip(d.etys_bus, km)]
        if "bus_source" in d:
            d["bus_source"] = d.bus_source.fillna("").astype(str) + " | " + pd.Series(note)
        else:
            d["notes"] = d.get("notes", pd.Series("", index=d.index)).fillna("").astype(str) + " | " + pd.Series(note)
        out[dst] = d
    return out


def reference_sites(sched: dict[str, pd.DataFrame], zones) -> pd.DataFrame:
    def rows(d, carrier=None):
        mw = pd.to_numeric(d.capacity_mw, errors="coerce").fillna(d.station_name.map(RESIDUAL_MW))
        return pd.DataFrame({"carrier": carrier if carrier else d.carrier, "station_name": d.station_name,
                             "bus": d.bus, "capacity_mw": mw})
    gas = sched["cp30_gas_station_schedule_2030_zonal.csv"]
    parts = [rows(sched["cp30_nuclear_station_schedule_2030_zonal.csv"], "nuclear").assign(
                 source="CP30 nuclear station schedule 2030"),
             rows(gas).assign(source="CP30 gas station schedule 2030"),
             rows(gas[gas.carrier.eq("CCGT")], "CHP").assign(
                 source="CP30 gas station schedule 2030, CCGTs (CHP: mostly gas-fired)"),
             rows(sched["cp30_biomass_station_schedule_2030_zonal.csv"], "biomass").assign(
                 source="CP30 biomass station schedule 2030")]
    dukes = pd.read_csv(UP / "resources/generators/DUKES/DUKES_2020_generators.csv")
    oil = dukes[dukes.fuel_type.str.contains("Gas oil", case=False, na=False)].dropna(subset=["lat", "lon"])
    zone, _ = zone_of(oil.lat, oil.lon, zones)
    parts.append(pd.DataFrame({"carrier": "oil", "station_name": oil.station_name.to_numpy(), "bus": zone.to_numpy(),
                               "capacity_mw": oil.capacity_mw.to_numpy(), "source": "DUKES 2020 gas-oil plants"}))
    ref = pd.concat(parts, ignore_index=True)
    ref = ref[ref.capacity_mw.gt(0)]
    if ref.capacity_mw.isna().any():
        raise ValueError(f"reference sites without a capacity: {ref[ref.capacity_mw.isna()].station_name.tolist()}")
    return ref


def main() -> None:
    zones = _zones()
    sched = schedules(zones)
    for name, d in sched.items():
        d.to_csv(OUT / name, index=False)
        print(f">> {OUT / name}: {len(d)} rows, zones {sorted(d.bus.unique())}")
    ref = reference_sites(sched, zones)
    ref.to_csv(OUT / "direct_reference_sites_zonal.csv", index=False)
    print(f">> {OUT / 'direct_reference_sites_zonal.csv'}")
    print(ref.groupby(["carrier", "bus"]).capacity_mw.sum().unstack(0).fillna(0).round(0).to_string())


if __name__ == "__main__":
    main()
