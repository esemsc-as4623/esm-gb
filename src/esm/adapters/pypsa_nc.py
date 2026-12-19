"""PyPSA netCDF (solved network) -> tidy table. Reads the file with xarray; does not import PyPSA.

Model-specific knowledge (which carrier means what, which link is which interconnector) comes from a
mapping YAML owned by the model, e.g. models/pypsa-gb/carriers.yaml:

    snapshot_timezone: UTC
    generators:        {<model carrier>: <canonical carrier> | null}     # null = not reported
    storage_units:     {<model carrier>: <canonical carrier>}
    interconnectors:   {<link name>: <ELEXON INT code>}                    # links to foreign buses
    gb_bus_prefix:     Z                                                    # optional: GB buses

Rows produced (region GB unless stated):
    generation/<carrier>          generators summed by canonical carrier
    available/<carrier>           p_max_pu * p_nom (variable generators only)
    curtailment/<carrier>         available - dispatched
    generation/<storage carrier>  storage discharge;  consumption/<storage carrier> charging (>= 0)
    flow/interconnector           per link, region = INT code, > 0 = import to GB
    price/wholesale               per GB bus (region = bus) and load-weighted GB mean (region GB)
    demand/total                  sum of loads
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml


def _frame(ds: xr.Dataset, var: str) -> pd.DataFrame:
    if var not in ds:
        return pd.DataFrame()
    da = ds[var]
    t = ds["snapshots_snapshot"].values if "snapshots_snapshot" in ds else ds["snapshots"].values
    return pd.DataFrame(da.values, index=t, columns=da[da.dims[1]].values)


def _static(ds: xr.Dataset, comp: str, attr: str) -> pd.Series:
    v = f"{comp}_{attr}"
    return pd.Series(ds[v].values, index=ds[f"{comp}_i"].values) if v in ds else pd.Series(dtype=object)


def _long(wide: pd.DataFrame, quantity: str, region_is_column: bool = False, carrier: str | None = None,
          unit: str = "MW") -> pd.DataFrame:
    if wide.empty:
        return pd.DataFrame()
    s = wide.stack().rename("value").reset_index()
    s.columns = ["time", "col", "value"]
    if region_is_column:
        s["region"], s["carrier"] = s["col"], carrier
    else:
        s["region"], s["carrier"] = "GB", s["col"]
    s["quantity"], s["unit"] = quantity, unit
    return s.drop(columns="col")


def read(path: str | Path, mapping: str | Path, source: str = "") -> pd.DataFrame:
    m = yaml.safe_load(Path(mapping).read_text())
    ds = xr.open_dataset(path)
    try:
        return _read(ds, m, source or str(path))
    finally:
        ds.close()


def _read(ds: xr.Dataset, m: dict, source: str) -> pd.DataFrame:
    parts = []
    gen_map = m.get("generators", {})
    carrier = _static(ds, "generators", "carrier")
    unknown = sorted(set(carrier) - set(gen_map))
    if unknown:
        raise ValueError(f"carriers missing from the mapping (map them, or to null): {unknown}")
    canon = carrier.map(gen_map).dropna()

    p = _frame(ds, "generators_t_p")
    parts.append(_long(p[canon.index.intersection(p.columns)].T.groupby(canon).sum().T, "generation"))

    pmax = _frame(ds, "generators_t_p_max_pu")
    if not pmax.empty:
        cols = pmax.columns.intersection(canon.index)
        avail = pmax[cols] * _static(ds, "generators", "p_nom").astype(float)[cols]
        avail_c = avail.T.groupby(canon[cols]).sum().T
        disp_c = p[cols].T.groupby(canon[cols]).sum().T
        parts.append(_long(avail_c, "available"))
        parts.append(_long(avail_c - disp_c, "curtailment"))

    su_map = m.get("storage_units", {})
    su_car = _static(ds, "storage_units", "carrier").map(su_map).dropna()
    for var, q in (("storage_units_t_p_dispatch", "generation"), ("storage_units_t_p_store", "consumption")):
        f = _frame(ds, var)
        if not f.empty:
            cols = f.columns.intersection(su_car.index)
            parts.append(_long(f[cols].T.groupby(su_car[cols]).sum().T, q))

    p0 = _frame(ds, "links_t_p0")
    ic = {}
    for link, code in (m.get("interconnectors") or {}).items():
        if link in p0.columns:
            ic.setdefault(code, []).append(link)
    if ic:
        flows = pd.DataFrame({code: -p0[links].sum(axis=1) for code, links in ic.items()})  # import > 0
        parts.append(_long(flows, "flow", region_is_column=True, carrier="interconnector"))

    price = _frame(ds, "buses_t_marginal_price")
    prefix = m.get("gb_bus_prefix")
    if not price.empty:
        foreign = set(_static(ds, "links", "bus1")[list(_static(ds, "links", "bus1").index.intersection(
            [l for links in ic.values() for l in links]))])
        gb = [b for b in price.columns if b not in foreign and (prefix is None or str(b).startswith(prefix))]
        price = price[gb]
        parts.append(_long(price, "price", region_is_column=True, carrier="wholesale", unit="GBP/MWh"))
        loads = _frame(ds, "loads_t_p")
        lbus = _static(ds, "loads", "bus")
        w = loads.T.groupby(lbus).sum().T.reindex(columns=gb).fillna(0) if not loads.empty else None
        if w is not None and (w.sum(axis=1) > 0).all():
            gbp = (price * w).sum(axis=1) / w.sum(axis=1)
        else:
            gbp = price.mean(axis=1)
        parts.append(_long(gbp.to_frame("wholesale"), "price", unit="GBP/MWh"))
        if not loads.empty:
            parts.append(_long(loads.sum(axis=1).to_frame("total"), "demand"))

    df = pd.concat([x for x in parts if not x.empty], ignore_index=True)
    t = pd.DatetimeIndex(df["time"])
    tz = m.get("snapshot_timezone", "UTC")
    df["time"] = (t.tz_localize(tz) if t.tz is None else t).tz_convert("UTC")
    steps = pd.Series(np.unique(df["time"])).diff().dropna()
    minutes = int(pd.Timedelta(steps.min()) / pd.Timedelta("1min")) if len(steps) else 60
    df["resolution"] = f"PT{minutes // 60}H" if minutes % 60 == 0 else f"PT{minutes}M"
    df["source"] = source
    return df[["time", "quantity", "carrier", "region", "value", "unit", "resolution", "source"]]
