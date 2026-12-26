"""Write NESO day-ahead boundary limits held at their quarterly median, in upstream's committed-cache format.

The half-hourly day-ahead limits (data/network/neso_day_ahead_constraint_limits.csv.gz, upstream) are set
after NESO knows the day's outages: giving them to the model tells it which days the grid was weak. The
quarterly median keeps the seasonal level of each boundary (outage seasons, ratings) and drops the
day-to-day detail, so the scored flows, curtailment and redispatch are not partly read from the input.
Read by upstream's aggregate_boundary constraint (network.transmission.outage_schedule.neso.committed_cache).

Usage (from the repo root):
    uv run python models/pypsa-gb/build_boundary_limits.py
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "build/PyPSA-GB/data/network/neso_day_ahead_constraint_limits.csv.gz"
OUT = Path(__file__).resolve().parent / "overlay/config/esm/neso_limits_quarterly_median.csv.gz"
BOUNDARIES = ("SCOTEX", "SSE-SP")


def build(src: Path = SRC, boundaries=BOUNDARIES) -> pd.DataFrame:
    d = pd.read_csv(src)
    d = d[d.boundary.isin(boundaries)].copy()
    t = pd.to_datetime(d.date)
    q = t.dt.year.astype(str) + "Q" + t.dt.quarter.astype(str)
    d["limit_mw"] = d.groupby([d.boundary, q]).limit_mw.transform("median")
    d["flow_mw"] = float("nan")       # the observed flow is a target: it stays out of a model input
    return d


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    d = build()
    d.to_csv(a.out, index=False, compression={"method": "gzip", "mtime": 0})
    print(f">> {a.out}: {len(d)} rows, {d.boundary.nunique()} boundaries, {d.date.min()} .. {d.date.max()}")


if __name__ == "__main__":
    main()
