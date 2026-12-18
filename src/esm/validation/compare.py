"""Compare two solved runs of the same scenario (e.g. one PyPSA version against another).

    esm-compare A.nc B.nc --mapping models/pypsa-gb/carriers.yaml [--labels A B] [--out DIR]

Reads both through the tidy adapter (no PyPSA import, so the files' PyPSA versions do not matter) and
reports, per quantity/carrier summed over GB regions: energy in A and B, their relative difference
and the largest hourly difference; for prices the mean and largest absolute difference; plus the
objectives. Two runs of the same model and inputs should agree to solver tolerance; anything larger
is a difference between the runs (version, code, data), not resolution or calibration.
Writes compare.json and compare.md to --out when given; prints the markdown table.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from esm.adapters import pypsa_nc


def _attrs(path: Path) -> dict:
    with xr.open_dataset(path) as ds:
        return {"objective": float(ds.attrs.get("network__objective", np.nan)),
                "pypsa_version": str(ds.attrs.get("network_pypsa_version", "?"))}


def _wide(df: pd.DataFrame) -> pd.DataFrame:
    """time x key, summed over regions for energy quantities, mean over regions for price."""
    df = df.assign(key=df["quantity"] + "/" + df["carrier"])
    price = df["quantity"] == "price"
    e = df[~price].groupby(["time", "key"])["value"].sum().unstack()
    p = df[price & (df["region"] == "GB")].groupby(["time", "key"])["value"].mean().unstack()
    return pd.concat([e, p], axis=1)


def compare(a: Path, b: Path, mapping: Path) -> dict:
    ta, tb = pypsa_nc.read(a, mapping), pypsa_nc.read(b, mapping)
    step_h = pd.Timedelta(ta["resolution"].iloc[0].replace("PT", "").lower()) / pd.Timedelta("1h")
    wa, wb = _wide(ta), _wide(tb)
    rows = []
    for key in sorted(set(wa.columns) | set(wb.columns)):
        sa = wa.get(key, pd.Series(dtype=float))
        sb = wb.get(key, pd.Series(dtype=float))
        sa, sb = sa.align(sb, join="outer")
        d = (sb - sa).abs()
        if key.startswith("price/"):
            rows.append({"key": key, "a": float(sa.mean()), "b": float(sb.mean()),
                         "rel_diff": float((sb.mean() - sa.mean()) / sa.mean()) if sa.mean() else np.nan,
                         "max_abs_diff": float(d.max()), "unit": "GBP/MWh (mean)"})
        else:
            ea, eb = float(sa.sum()) * step_h / 1e6, float(sb.sum()) * step_h / 1e6     # MW x h -> TWh
            rows.append({"key": key, "a": ea, "b": eb,
                         "rel_diff": (eb - ea) / ea if ea else (0.0 if eb == 0 else np.inf),
                         "max_abs_diff": float(d.max()), "unit": "TWh (max diff MW)"})
    oa, ob = _attrs(a), _attrs(b)
    return {"a": {"path": str(a), **oa}, "b": {"path": str(b), **ob},
            "objective_rel_diff": (ob["objective"] - oa["objective"]) / oa["objective"],
            "series": rows}


def markdown(res: dict, labels: tuple[str, str]) -> str:
    la, lb = labels
    out = [f"| | {la} | {lb} | rel. diff |", "|---|---|---|---|",
           f"| PyPSA | {res['a']['pypsa_version']} | {res['b']['pypsa_version']} | |",
           f"| objective (GBP) | {res['a']['objective']:,.0f} | {res['b']['objective']:,.0f} | "
           f"{res['objective_rel_diff']:+.2e} |", "",
           f"| series | unit | {la} | {lb} | rel. diff | max abs diff |", "|---|---|---|---|---|---|"]
    for r in res["series"]:
        out.append(f"| {r['key']} | {r['unit']} | {r['a']:.4g} | {r['b']:.4g} | {r['rel_diff']:+.2e} | "
                   f"{r['max_abs_diff']:.3g} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--mapping", type=Path, required=True)
    ap.add_argument("--labels", nargs=2, default=("A", "B"))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    res = compare(a.a, a.b, a.mapping)
    md = markdown(res, tuple(a.labels))
    print(md)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "compare.json").write_text(json.dumps(res, indent=1, default=float))
        (a.out / "compare.md").write_text(md + "\n")


if __name__ == "__main__":
    main()
