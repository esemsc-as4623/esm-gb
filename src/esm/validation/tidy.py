"""The interim common table that observed loaders and model adapters both produce.

Until the common results format (separate repo) is integrated, everything compared is a long table:

    time        UTC timestamp of the START of the period (tz-aware)
    quantity    generation | consumption | flow | price | demand | curtailment | ...
    carrier     canonical carrier (see CARRIERS) or a sub-type (e.g. 'wholesale', 'national')
    region      'GB', a model zone/bus, or an interconnector code (INTFR, ...)
    value       float
    unit        MW | GBP/MWh | ...
    resolution  ISO 8601 duration of each period: PT5M, PT30M, PT1H
    source      where the row came from ('elexon_bmrs/FUELHH', 'pypsa-gb/<run>/<scenario>')

A series is named by its key "quantity/carrier" (e.g. "generation/nuclear"); leakage declarations
use the same keys. Sign conventions: generation >= 0; flow > 0 is an IMPORT into GB (as ELEXON INT*).
"""
from __future__ import annotations

import pandas as pd

COLUMNS = ["time", "quantity", "carrier", "region", "value", "unit", "resolution", "source"]

CARRIERS = {
    "nuclear", "gas_ccgt", "gas_ocgt", "coal", "oil", "biomass", "hydro", "pumped_storage",
    "battery", "wind_onshore", "wind_offshore", "wind_embedded", "wind_metered", "solar",
    "waste", "landfill_gas", "biogas", "sewage_gas", "advanced_biofuel", "marine", "other",
    "interconnector", "load_shedding",
}


def key(quantity: str, carrier: str) -> str:
    return f"{quantity}/{carrier}"


def check(df: pd.DataFrame) -> pd.DataFrame:
    """Validate a tidy table; returns it with 'key' added."""
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"tidy table is missing columns {missing}")
    if not isinstance(df["time"].dtype, pd.DatetimeTZDtype) or str(df["time"].dt.tz) != "UTC":
        raise ValueError("tidy 'time' must be tz-aware UTC (period start)")
    df = df.copy()
    df["key"] = df["quantity"] + "/" + df["carrier"]
    return df


def series(df: pd.DataFrame, keys: list[str], region: str | None = "GB", resolution: str | None = None,
           how: str = "sum") -> pd.Series:
    """Sum the series named by keys (in one region; region=None sums all regions, e.g. every
    interconnector), optionally resampled to `resolution`.

    Resampling takes the mean of the native periods in each target period and is refused when
    the target is finer than the native resolution. Target periods not fully covered are NaN,
    so gaps are never filled silently.
    """
    sub = df[df["key"].isin(keys) & ((df["region"] == region) if region is not None else True)]
    if region is None:
        sub = sub.groupby(["time", "key", "resolution"], as_index=False)["value"].sum()
    if sub.empty:
        raise KeyError(f"no rows for {keys} in region {region}")
    found = set(sub["key"])
    if found != set(keys):
        raise KeyError(f"missing series {sorted(set(keys) - found)} (have {sorted(found)})")
    native = pd.Timedelta(_one(sub["resolution"]))
    wide = sub.pivot_table(index="time", columns="key", values="value", aggfunc="first")
    if how == "sum":
        s = wide.sum(axis=1, min_count=len(keys))     # NaN unless every component is present
    elif how == "mean":
        s = wide.mean(axis=1)
    else:
        raise ValueError(how)
    s = s.sort_index()
    if resolution is None:
        return s
    target = pd.Timedelta(resolution)
    if target < native:
        raise ValueError(f"cannot score at {resolution}: native resolution is {native}")
    if target == native:
        return s
    per = int(target / native)
    g = s.resample(target)
    out = g.mean()
    out[g.count() < per] = float("nan")
    return out


def _one(values: pd.Series) -> str:
    u = values.unique()
    if len(u) != 1:
        raise ValueError(f"mixed resolutions {list(u)} in one series")
    return u[0]
