"""Hourly signals built from observed data, for out-of-distribution detection.

Each builder returns an hourly pd.Series (UTC index, mean of the native periods in each hour) built
only from raw observed data via the loaders, so the whole chain is reproducible from the raw files.

    demand            INDO national demand outturn (excludes embedded wind/solar output)        MW
    wind              AGWS onshore + offshore                                                   MW
    solar             AGWS solar                                                                 MW
    residual_load     INDO - FUELHH transmission wind: what nuclear, thermal, storage and
                      imports had to meet                                                       MW
    vre_cf            (wind + solar) / installed-capacity proxy (rolling 365-day 99.5th
                      percentile of each, so fleet growth does not read as a trend)              -
    price             MID (APX) price                                                       GBP/MWh
    price_spread      daily max - min of price, repeated over the day's hours               GBP/MWh
    system_price      system buy price (DISEBSP)                                            GBP/MWh
    imbalance         |net imbalance volume| (DISEBSP), a grid-stress proxy                     MWh
    gas_share         (CCGT + OCGT) / total FUELHH generation                                      -
    ic_net            net interconnector import (sum of FUELHH INT*)                             MW
"""
from __future__ import annotations


import pandas as pd

from esm.observed import elexon


def _hourly(df: pd.DataFrame, keys: list[str], region: str | None = "GB") -> pd.Series:
    df = df.assign(key=df["quantity"] + "/" + df["carrier"])
    sub = df[df["key"].isin(keys)]
    if region is not None:
        sub = sub[sub["region"] == region]
    s = sub.groupby("time")["value"].sum(min_count=1)
    return s.resample("1h").mean()


def _capacity_proxy(s: pd.Series) -> pd.Series:
    return s.rolling("365D", min_periods=24 * 90).quantile(0.995).bfill()


class Signals:
    def __init__(self, elexon_version: str | None = None):
        self.v = elexon_version or elexon.latest_version()
        self._cache: dict[str, pd.DataFrame] = {}

    def _t(self, name: str) -> pd.DataFrame:
        if name not in self._cache:
            self._cache[name] = {
                "FUELHH": lambda: elexon.tidy_generation("FUELHH", self.v),
                "AGWS": lambda: elexon.tidy_wind_solar(self.v),
                "DEMAND": lambda: elexon.tidy_demand(self.v),
                "MID": lambda: elexon.tidy_price(self.v),
            }[name]()
        return self._cache[name]

    def demand(self):
        return _hourly(self._t("DEMAND"), ["demand/national"])

    def wind(self):
        # BM-metered wind (FUELHH), not AGWS (B1630): AGWS reports offshore wind at 0.5-0.8 GW from May to
        # October 2024 (about 5 GW metered) and mislabels onshore/offshore, so it read as a 2024 drought.
        return _hourly(self._t("FUELHH"), ["generation/wind_metered"])

    def solar(self):
        return _hourly(self._t("AGWS"), ["generation/solar"])

    def residual_load(self):
        return self.demand() - _hourly(self._t("FUELHH"), ["generation/wind_metered"])

    def vre_cf(self):
        w, s = self.wind(), self.solar()
        cap_w, cap_s = _capacity_proxy(w), _capacity_proxy(s)
        return (w + s) / (cap_w + cap_s)

    def price(self):
        return _hourly(self._t("MID"), ["price/wholesale"])

    def price_spread(self):
        p = self.price()
        d = p.resample("D")
        return (d.max() - d.min()).reindex(p.index, method="ffill")

    def _sysprice(self) -> pd.DataFrame:
        raw = elexon.load_raw("SYSPRICE", self.v)
        return raw.set_index("startTime")

    def system_price(self):
        return self._sysprice()["systemBuyPrice"].astype(float).resample("1h").mean()

    def imbalance(self):
        return self._sysprice()["netImbalanceVolume"].astype(float).abs().resample("1h").mean()

    def gas_share(self):
        g = self._t("FUELHH")
        gen = g[g["quantity"] == "generation"]
        tot = gen.groupby("time")["value"].sum()
        gas = gen[gen["carrier"].isin(["gas_ccgt", "gas_ocgt"])].groupby("time")["value"].sum()
        return (gas / tot).resample("1h").mean()

    def ic_net(self):
        return _hourly(self._t("FUELHH"), ["flow/interconnector"], region=None)

    def get(self, name: str) -> pd.Series:
        s = getattr(self, name)()
        s.name = name
        return s


NAMES = ["demand", "wind", "solar", "residual_load", "vre_cf", "price", "price_spread",
         "system_price", "imbalance", "gas_share", "ic_net"]
