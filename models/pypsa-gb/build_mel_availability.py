"""Monthly availability caps for PyPSA-GB's gas and coal units from ELEXON maximum export limits (MEL).

A cost-based model with every thermal unit fully available runs more gas at peaks than the real fleet could:
outages, derates and closures are not costs. MEL is each BM unit's declared export limit per half-hour. Here
it becomes a station-by-month cap through upstream's existing input
``thermal.availability_factors.generator_monthly_file`` (scripts/generators/support_scheme_tranches.py,
apply_generator_monthly_availability: a cap that replaces the carrier factor for that month; no patch).

    uv run python models/pypsa-gb/build_mel_availability.py 2019 2020

Model unit -> BM units: the JRC match table beside the efficiency file (models/pypsa-gb/build_unit_efficiency.py)
plus ALIASES for stations JRC does not cover. Per unit, MEL (latest notification in force) is carried forward until
redeclared, and zero spells shorter than a day count as available (clean()). Factor = monthly mean of the
station's summed MEL / the model's capacity, clipped to [0, 1]. A station-month
with MEL on fewer than MIN_COVERAGE of its half-hours gets no row (the unit keeps its default) and is listed.
Writes models/pypsa-gb/overlay/config/esm/thermal_monthly_availability_mel.csv.

MEL is declared, not audited: units sometimes lower it for commercial reasons. Read it as a cap, never a floor.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from esm.observed import elexon

HERE = Path(__file__).resolve().parent
MATCHES = HERE / "overlay/config/esm/thermal_unit_efficiency_jrc_matches.csv"
OUT = HERE / "overlay/config/esm/thermal_monthly_availability_mel.csv"
CARRIERS = ("CCGT", "OCGT", "coal")
MIN_COVERAGE = 0.5
SHORT_ZERO_HALF_HOURS = 48
#: Model stations JRC leaves unmatched whose BM units are certain.
ALIASES = {
    "Fiddler’s Ferry": ["FIDL-1", "FIDL-2", "FIDL-3", "FIDL-4"],
    "Drax - coal units": ["DRAXX-5", "DRAXX-6"],
}


def station_units() -> pd.DataFrame:
    m = pd.read_csv(MATCHES)
    m = m[m.carrier.isin(CARRIERS)]
    rows = [(r.generator, r.carrier, r.model_MW, u.strip())
            for r in m.itertuples() if isinstance(r.jrc_units, str) for u in r.jrc_units.split(",")]
    for g, units in ALIASES.items():
        hit = m[m.generator.eq(g)]
        if len(hit):
            rows += [(g, hit.carrier.iloc[0], hit.model_MW.iloc[0], u) for u in units]
    return pd.DataFrame(rows, columns=["generator", "carrier", "model_MW", "bmu"]).drop_duplicates()


def clean(wide: pd.DataFrame) -> pd.DataFrame:
    """Per BM unit: carry each MEL forward until redeclared, and read zero spells shorter than a day as available.

    ELEXON reports a unit's MEL when it is declared; it stands until the next declaration, so gaps are carried
    forward (never back: half-hours before a unit's first record stay missing). Zero spells shorter than
    SHORT_ZERO_HALF_HOURS mostly start at 22-23 h UTC: units declaring themselves unavailable overnight because
    they do not plan to run. That is a dispatch decision, not availability, and capping the model with it would
    feed the observed schedule back in; such spells take the unit's last non-zero MEL.
    """
    wide = wide.ffill()
    for u in wide:
        s = wide[u]
        zero = s.lt(1)
        spell = (zero != zero.shift()).cumsum()
        length = zero.groupby(spell).transform("size")
        short = zero & length.lt(SHORT_ZERO_HALF_HOURS)
        wide[u] = s.where(~short, s.where(~zero).ffill())
    return wide


def build(years: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    su = station_units()
    mel = elexon.tidy_units("MELS")
    mel = mel[mel.nationalGridBmUnit.isin(su.bmu)]
    rows, gaps = [], []
    for year in years:
        y = mel[mel.time.dt.year.eq(year)]
        wide = y.pivot_table(index="time", columns="nationalGridBmUnit", values="mw", aggfunc="mean")
        full = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="30min", tz="UTC", inclusive="left")
        wide = clean(wide.reindex(full))
        for (g, car, cap), grp in su.groupby(["generator", "carrier", "model_MW"]):
            cols = [u for u in grp.bmu if u in wide]
            if not cols:
                gaps.append({"generator": g, "year": year, "month": "all", "coverage": 0.0})
                continue
            s = wide[cols]
            has = s.notna().any(axis=1)
            tot = s.sum(axis=1, min_count=1)
            for month in range(1, 13):
                k = s.index.month == month
                cov = float(has[k].mean())
                if cov < MIN_COVERAGE:
                    gaps.append({"generator": g, "year": year, "month": month, "coverage": round(cov, 3)})
                    continue
                f = float(tot[k].mean() / cap)
                rows.append({"generator": g, "year": year, "month": month,
                             "availability_factor": round(min(max(f, 0.0), 1.0), 6),
                             "evidence": "ELEXON MELS (maximum export limit)",
                             "notes": f"monthly mean of summed MEL over {cap:.0f} MW, BM units {' '.join(cols)}, "
                                      f"MEL coverage {cov:.0%}, raw ratio {f:.3f}",
                             "fixed": False})
    return pd.DataFrame(rows), pd.DataFrame(gaps)


def main(argv: list[str] | None = None) -> None:
    years = [int(a) for a in (argv if argv is not None else sys.argv[1:])] or [2019, 2020]
    rows, gaps = build(years)
    rows.to_csv(OUT, index=False)
    print(f">> {OUT.relative_to(HERE.parent.parent)}: {len(rows)} station-months, {rows.generator.nunique()} stations")
    print(rows.assign(cap=rows.availability_factor).groupby("year").cap.describe().round(3).to_string())
    if len(gaps):
        print(f">> no row (MEL coverage < {MIN_COVERAGE:.0%}):")
        print(gaps.groupby(["generator", "year"]).month.apply(lambda m: ",".join(map(str, m))).to_string())


if __name__ == "__main__":
    main()
