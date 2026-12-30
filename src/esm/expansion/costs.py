"""Technology costs: one tidy table (expansion/costs.csv), every value with its source.

Columns: technology, parameter, year, value, unit, price_year, source, url, note.
parameter is one of capex (GBP/kW), fom (GBP/kW/yr), vom (GBP/MWh), lifetime (years), efficiency (share),
capex_energy (GBP/kWh, storage energy), lifetime_energy (years), co2_intensity (tCO2/MWh fuel), fuel (GBP/MWh fuel).
year is the commissioning year the value applies to (DESNZ gives 2025, 2030, 2035, 2040); values are
interpolated between years and held flat outside them. All money is restated to one price year with the
CPI table in the same file (technology '_cpi', parameter 'index').
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

PARAMS = {"capex", "fom", "vom", "lifetime", "lifetime_energy", "efficiency", "capex_energy", "co2_intensity", "fuel"}
MONEY = {"capex", "fom", "vom", "capex_energy", "fuel"}


def load(path: Path, price_year: int) -> pd.DataFrame:
    t = pd.read_csv(path, comment="#")
    bad = set(t.parameter) - PARAMS - {"index"}
    if bad:
        raise ValueError(f"{path}: unknown parameters {sorted(bad)}")
    cpi = t[t.technology.eq("_cpi")].set_index("year").value
    t = t[t.technology.ne("_cpi")].copy()
    money = t.parameter.isin(MONEY)
    missing = set(t.loc[money, "price_year"].dropna().astype(int)) - set(cpi.index) - {price_year}
    if money.any() and (missing or price_year not in cpi.index):
        raise ValueError(f"{path}: no CPI index for price years {sorted(missing | {price_year})}")
    t.loc[money, "value"] = t.loc[money].apply(
        lambda r: r.value * cpi[price_year] / cpi[int(r.price_year)], axis=1)
    t.loc[money, "price_year"] = price_year
    return t


def value(t: pd.DataFrame, technology: str, parameter: str, year: int, default=None) -> float:
    """The parameter for a technology commissioned in `year` (linear between tabulated years)."""
    s = t[(t.technology == technology) & (t.parameter == parameter)].set_index("year").value.sort_index()
    if s.empty:
        if default is None:
            raise KeyError(f"no {parameter} for {technology}")
        return default
    return float(np.interp(year, s.index.astype(float), s.values))


def annuity(rate: float, lifetime: float) -> float:
    return rate / (1 - (1 + rate) ** -lifetime) if rate else 1 / lifetime


def capital_cost(t: pd.DataFrame, technology: str, year: int, rate: float) -> float:
    """Annualised investment plus fixed O&M, GBP/MW/yr (PyPSA's capital_cost)."""
    life = value(t, technology, "lifetime", year)
    return 1e3 * (value(t, technology, "capex", year) * annuity(rate, life) + value(t, technology, "fom", year, 0.0))


def energy_capital_cost(t: pd.DataFrame, technology: str, year: int, rate: float) -> float:
    """Storage energy: annualised GBP/MWh/yr (energy lifetime if given, else the power lifetime)."""
    life = value(t, technology, "lifetime_energy", year, value(t, technology, "lifetime", year))
    return 1e3 * value(t, technology, "capex_energy", year) * annuity(rate, life)


def marginal_cost(t: pd.DataFrame, technology: str, year: int, carbon_price: float = 0.0) -> float:
    """GBP/MWh electric: VOM + fuel / efficiency + carbon price x intensity / efficiency."""
    eff = value(t, technology, "efficiency", year, 1.0) or 1.0
    fuel = value(t, technology, "fuel", year, 0.0)
    co2 = value(t, technology, "co2_intensity", year, 0.0)
    return value(t, technology, "vom", year, 0.0) + (fuel + carbon_price * co2) / eff
