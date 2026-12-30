"""Build expansion/costs.csv from its sources, each row traced (expansion/DESIGN.md §8).

Order of preference, set with the user on 2026-12-29:
  1. DESNZ Electricity Generation Costs 2023, Annex A 'Technical and cost assumptions' (medium case,
     real 2021 prices): capex = pre-development + construction + infrastructure; fixed O&M = fixed O&M +
     insurance + connection and use of system charges.
  2. PyPSA technology-data (the version in data/external/technology_data/VERSION) for what DESNZ lacks
     (storage, nuclear, LDES placeholders). Each row keeps technology-data's own 'source' column, which
     names the original study. Money there is in EUR of 'currency_year' (2025): converted at the ECB
     annual average EUR/GBP of that year, then restated by ONS CPI like everything else.
Also writes expansion/costs_comparison.csv: DESNZ against technology-data where both cover a technology,
with the ratio, so large disagreements are visible (flag > 30%).

usage: python -m esm.expansion.sources [--out expansion/costs.csv]
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DESNZ = ROOT / "data/external/desnz_generation_costs_2023/annex-a-additional-estimates-and-key-assumptions.xlsx"
DESNZ_URL = ("https://assets.publishing.service.gov.uk/media/6555cb6d046ed4000d8b99bb/"
             "annex-a-additional-estimates-and-key-assumptions.xlsx")
TD = ROOT / "data/external/technology_data"

# ONS CPI all items, annual average, 2015=100 (series D7BT, MM23), fetched 2026-12-29
CPI = {2015: 100.0, 2018: 105.9, 2019: 107.8, 2020: 108.7, 2021: 111.6, 2022: 121.7, 2023: 130.5, 2024: 133.9,
       2025: 138.4}
CPI_URL = "https://www.ons.gov.uk/economy/inflationandpriceindices/timeseries/d7bt/mm23"
# ECB reference rate, GBP per EUR, annual average (EXR.A.GBP.EUR.SP00.A), fetched 2026-12-29
EUR_GBP = {2020: 0.8897, 2021: 0.8596, 2022: 0.8528, 2023: 0.8698, 2024: 0.8466, 2025: 0.8568}
FX_URL = "https://data-api.ecb.europa.eu/service/data/EXR/A.GBP.EUR.SP00.A"

# our technology -> DESNZ column header
DESNZ_MAP = {
    "wind_offshore": "Offshore Wind", "wind_offshore_floating": "Floating Offshore Windr2",
    "wind_onshore": "Onshore Windr", "solar_pv": "Large-scale Solar", "ccgt": "CCGT H Class",
    "ocgt": "OCGT 300MW 500 hr", "ccgt_h2": "Hydrogen CCGT (NOAK)", "biomass": "Dedicated Biomass",
    "tidal_stream": "Tidal Stream Energyr2", "wave": "Wave", "hydro_storage": "Hydro Large Storage",
}
# technology-data names for the comparison (same technology, other source)
TD_COMPARE = {"wind_offshore": "offwind", "wind_onshore": "onwind", "solar_pv": "solar-utility", "ccgt": "CCGT",
              "ocgt": "OCGT", "wind_offshore_floating": "offwind-float"}


def desnz_rows() -> pd.DataFrame:
    d = pd.read_excel(DESNZ, sheet_name="Technical and cost assumptions", header=None)
    tech = d.iloc[0].ffill()
    year = d.iloc[1]
    label = d.iloc[:, 0].ffill().astype(str).str.strip()
    case = d.iloc[:, 1].astype(str).str.strip()

    def row(name, sub=None):
        m = label.str.startswith(name) & (case.eq(sub) if sub else True)
        return d[m].iloc[0]

    size = row("Reference plant size")
    rows = []
    for ours, col in DESNZ_MAP.items():
        for j in [j for j in d.columns if tech[j] == col and re.match(r"\d{4}", str(year[j]))]:
            y = int(re.match(r"\d{4}", str(year[j])).group())   # labels such as '2030\n(FOAK)'
            stage = re.search(r"\((\w+)\)", str(year[j]))
            pre = d.loc[label.str.startswith("Pre-development cost").idxmax() + 1, j]          # Medium
            con = d.loc[label.str.startswith("Construction cost").idxmax() + 1, j]             # Medium
            infra = d.loc[label.str.startswith("Infrastructure").idxmax() + 1, j] / size[j]    # £'000 / MW = £/kW
            fom = (row("Fixed O&M")[j] + row("Insurance")[j] + row("Connection and use")[j]) / 1e3
            vals = {"capex": pre + con + infra, "fom": fom, "vom": row("Variable O&M")[j],
                    "lifetime": row("Operating lifetime")[j], "efficiency": row("Average fuel efficiency")[j]}
            units = {"capex": "GBP/kW", "fom": "GBP/kW/yr", "vom": "GBP/MWh", "lifetime": "years", "efficiency": ""}
            for p, v in vals.items():
                if pd.isna(v) or (p in ("efficiency", "lifetime") and float(v) <= 0):
                    continue      # DESNZ gives 0 efficiency for wind, solar, hydro: not a value
                rows.append(dict(technology=ours, parameter=p, year=y, value=float(v), unit=units[p],
                                 price_year=2021 if units[p].startswith("GBP") else None,
                                 source=f"DESNZ Electricity Generation Costs 2023, Annex A ({col}"
                                        + (f", {stage.group(1)}" if stage else "") + ", medium)",
                                 url=DESNZ_URL, note="capex = pre-development + construction + infrastructure"
                                 if p == "capex" else ("fixed O&M + insurance + TNUoS" if p == "fom" else "")))
    return pd.DataFrame(rows)


def _td(year: int) -> pd.DataFrame:
    return pd.read_csv(TD / f"costs_{year}.csv")


def _get(t, tech, par):
    r = t[(t.technology == tech) & (t.parameter == par)]
    if r.empty:
        raise KeyError(f"technology-data: no {par} for {tech}")
    return r.iloc[0]


def _gbp(r) -> float:
    cy = int(r.currency_year)
    return r.value * EUR_GBP[cy]


def td_rows(years=(2030, 2035, 2040)) -> pd.DataFrame:
    ver = (TD / "VERSION").read_text().strip()
    url = f"https://github.com/PyPSA/technology-data/tree/{ver}/outputs"
    rows = []

    def add(ours, par, y, v, unit, r, price_year=None, note=""):
        rows.append(dict(technology=ours, parameter=par, year=y, value=float(v), unit=unit, price_year=price_year,
                         source=f"PyPSA technology-data {ver} ({r.technology}); original: {r.source}",
                         url=url, note=note))

    for y in years:
        t = _td(y)
        # Li-ion battery: inverter = power, storage = energy
        inv, sto = _get(t, "battery inverter", "investment"), _get(t, "battery storage", "investment")
        add("battery", "capex", y, _gbp(inv), "GBP/kW", inv, int(inv.currency_year))
        add("battery", "capex_energy", y, _gbp(sto), "GBP/kWh", sto, int(sto.currency_year))
        f = _get(t, "battery inverter", "FOM")
        add("battery", "fom", y, _gbp(inv) * f.value / 100, "GBP/kW/yr", f, int(inv.currency_year), "FOM % of inverter capex")
        e = _get(t, "battery inverter", "efficiency")
        add("battery", "efficiency", y, e.value ** 2, "", e, note="round trip = inverter efficiency squared")
        add("battery", "lifetime", y, _get(t, "battery inverter", "lifetime").value, "years",
            _get(t, "battery inverter", "lifetime"), note="inverter (power) lifetime")
        add("battery", "lifetime_energy", y, _get(t, "battery storage", "lifetime").value, "years",
            _get(t, "battery storage", "lifetime"), note="storage (energy) lifetime")
        # nuclear (fixed at pathway values in the base design; costs for sensitivities)
        for par, unit in (("investment", "GBP/kW"), ("VOM", "GBP/MWh"), ("fuel", "GBP/MWh")):
            r = _get(t, "nuclear", par)
            add("nuclear", {"investment": "capex", "VOM": "vom", "fuel": "fuel"}[par], y, _gbp(r), unit, r,
                int(r.currency_year))
        r = _get(t, "nuclear", "FOM")
        add("nuclear", "fom", y, _gbp(_get(t, "nuclear", "investment")) * r.value / 100, "GBP/kW/yr", r,
            int(_get(t, "nuclear", "investment").currency_year), "FOM % of capex")
        for par in ("efficiency", "lifetime"):
            r = _get(t, "nuclear", par)
            add("nuclear", par, y, r.value, "" if par == "efficiency" else "years", r)
        # LDES placeholders until the user's compilation: liquid air and adiabatic compressed air
        for ours, ch, dis, st in (("laes", "Liquid-Air-charger", "Liquid-Air-discharger", "Liquid-Air-store"),
                                  ("acaes", "Compressed-Air-Adiabatic-bicharger", None, "Compressed-Air-Adiabatic-store")):
            c = _get(t, ch, "investment")
            power = _gbp(c) / 1e3 + (_gbp(_get(t, dis, "investment")) / 1e3 if dis else 0)
            add(ours, "capex", y, power, "GBP/kW", c, int(c.currency_year),
                "charger + discharger" if dis else "bicharger")
            s = _get(t, st, "investment")
            add(ours, "capex_energy", y, _gbp(s) / 1e3, "GBP/kWh", s, int(s.currency_year))
            fom = _gbp(c) / 1e3 * _get(t, ch, "FOM").value / 100
            if dis:
                fom += _gbp(_get(t, dis, "investment")) / 1e3 * _get(t, dis, "FOM").value / 100
            add(ours, "fom", y, fom, "GBP/kW/yr", _get(t, ch, "FOM"), int(c.currency_year), "power-side FOM only")
            eff = _get(t, ch, "efficiency").value * (_get(t, dis, "efficiency").value if dis else 1)
            add(ours, "efficiency", y, eff, "", _get(t, ch, "efficiency"), note="round trip")
            add(ours, "lifetime", y, _get(t, ch, "lifetime").value, "years", _get(t, ch, "lifetime"))
    return pd.DataFrame(rows)


def comparison(desnz: pd.DataFrame, price_year: int) -> pd.DataFrame:
    out = []
    for ours, tdname in TD_COMPARE.items():
        for y in (2030, 2035, 2040):
            t = _td(y)
            try:
                inv = _get(t, tdname, "investment")
            except KeyError:
                continue
            td_gbp = _gbp(inv) * CPI[price_year] / CPI[int(inv.currency_year)]
            dz = desnz[(desnz.technology == ours) & (desnz.parameter == "capex") & (desnz.year == y)]
            if dz.empty:
                continue
            dz_gbp = dz.value.iloc[0] * CPI[price_year] / CPI[2021]
            out.append(dict(technology=ours, year=y, desnz_capex=round(dz_gbp), techdata_capex=round(td_gbp),
                            ratio_td_over_desnz=round(td_gbp / dz_gbp, 2), price_year=price_year,
                            flag=abs(td_gbp / dz_gbp - 1) > 0.3))
    return pd.DataFrame(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "expansion/costs.csv")
    ap.add_argument("--price-year", type=int, default=2024, help="price year of the comparison table")
    a = ap.parse_args(argv)
    dz, td = desnz_rows(), td_rows()
    cpi = pd.DataFrame([dict(technology="_cpi", parameter="index", year=y, value=v, unit="2015=100",
                             price_year=None, source="ONS CPI D7BT annual average", url=CPI_URL, note="")
                        for y, v in CPI.items()])
    table = pd.concat([cpi, dz, td], ignore_index=True)
    header = ("# Expansion costs (esm.expansion.sources). Built from DESNZ Electricity Generation Costs 2023 (Annex A,\n"
              "# medium) first, PyPSA technology-data for what DESNZ lacks. Money restated by esm.expansion.costs\n"
              "# with the _cpi rows. EUR rows converted at ECB annual EUR/GBP of the currency year "
              f"({FX_URL}).\n")
    a.out.write_text(header + table.to_csv(index=False))
    cmp = comparison(dz, a.price_year)
    cmp.to_csv(a.out.with_name("costs_comparison.csv"), index=False)
    print(f">> {a.out} ({len(table)} rows)")
    print(cmp.to_string(index=False))


if __name__ == "__main__":
    main()
