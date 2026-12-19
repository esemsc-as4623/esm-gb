"""ENTSO-E TYNDP 2024 Market Model output files -> tidy tables for chosen nodes.

    esm-tyndp data/external/tyndp2024/MMStandardOutputFile_NT2030_Plexos_CY2009_2.5_v40.xlsx \
        --nodes UK00 --out data/derived/references/tyndp2024

The 'Yearly Outputs' sheet holds, per node column, blocks of rows: annual generation (GWh) by
technology, full-load hours, capacities, emissions, prices and so on. The first column names the block
(only on its first row), the second the item. Values are the cached results of the workbook's formulas,
so the file must have been saved by Excel (the published files are).
Output: tyndp_<scenario><year>_yearly.csv with columns scenario, year, climate_year, node, block, item,
value; the unit is in the block name, as published.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

NAME_RE = re.compile(r"MMStandardOutputFile_(?P<scenario>[A-Z]+)(?P<year>\d{4})_(?P<tool>\w+?)_CY(?P<cy>\d{4})")


def read_yearly(path: str | Path, nodes: list[str]) -> pd.DataFrame:
    import openpyxl

    path = Path(path)
    meta = NAME_RE.search(path.name)
    if meta is None:
        raise ValueError(f"not a TYNDP Market Model output file name: {path.name}")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = list(wb["Yearly Outputs"].iter_rows(values_only=True))
    hdr_i = next(i for i, r in enumerate(rows) if r and r[0] == "Output type")
    hdr = rows[hdr_i]
    missing = [n for n in nodes if n not in hdr]
    if missing:
        raise KeyError(f"nodes not in {path.name}: {missing}")
    cols = {n: hdr.index(n) for n in nodes}
    out, block = [], None
    for r in rows[hdr_i + 1:]:
        if not r or r[1] is None:
            continue
        block = r[0] if r[0] is not None else block
        for n, j in cols.items():
            v = r[j]
            if isinstance(v, str) and v.startswith("="):
                raise ValueError(f"{path.name}: uncached formula for {block}/{r[1]}; open and save it in Excel")
            out.append({"scenario": meta["scenario"], "year": int(meta["year"]), "climate_year": int(meta["cy"]),
                        "node": n, "block": block, "item": r[1], "value": v})
    df = pd.DataFrame(out)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--nodes", default="UK00", help="comma-separated node codes (GB: UK00)")
    ap.add_argument("--out", default="data/derived/references/tyndp2024")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in a.files:
        df = read_yearly(f, [n.strip() for n in a.nodes.split(",")])
        s = df.iloc[0]
        dest = out / f"tyndp_{s.scenario}{s.year}_CY{s.climate_year}_yearly.csv"
        df.to_csv(dest, index=False)
        print(f"{len(df)} rows -> {dest}")


if __name__ == "__main__":
    main()
