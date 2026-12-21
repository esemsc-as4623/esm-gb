"""ONS: the daily System Average Price (SAP) of gas, fetched raw, then written as a model input.

Raw first, as for ELEXON (elexon.py): the workbook is stored exactly as received, with a manifest
line recording the URL, HTTP status, bytes and sha256.

Layout (ESM_DATA_DIR defaults to <repo>/data):
    $ESM_DATA_DIR/observed/ons/<version>/SOURCE.yaml
    $ESM_DATA_DIR/observed/ons/<version>/SAP_GAS/<workbook>.xlsx
    $ESM_DATA_DIR/observed/ons/<version>/SAP_GAS/manifest.jsonl

<version> is the retrieval date. ONS republishes the whole series with each release, so the newest
version is the one read.

Usage:
    esm-fetch-ons                        # fetch the latest workbook, version = today
    esm-fetch-ons --model-input models/pypsa-gb/overlay/data/esm/daily_fuel_prices.csv
                                         # also write the daily price file PyPSA-GB reads
                                         # (marginal_costs.daily_prices, patch 0011)

Dataset (checked 2026-12-21):
    SAP_GAS   System Average Price of gas, GB, daily ("SAP actual day"), p/kWh, from 2018-01-01 with
              no missing days (3,269 rows to 2026-12-13 in the 17 December 2026 release). The average
              price of trades on the On-the-Day Commodity Market for each gas day (05:00 to 05:00 UK
              time); the model input takes the gas day as the calendar date. Source: National Gas
              Transmission, published by ONS in its real-time indicators, Open Government Licence v3.0.
              https://www.ons.gov.uk/economy/economicoutputandproductivity/output/datasets/systemaveragepricesapofgas

It is an observed input, not a target: no scored quantity is measured by it. It is set on the same
day as the electricity it prices, so the model is given the day's gas price, not a forecast of it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from esm.observed.elexon import USER_AGENT, data_dir

SOURCE_ID = "ons"
SITE = "https://www.ons.gov.uk"
SAP_PAGE = f"{SITE}/economy/economicoutputandproductivity/output/datasets/systemaveragepricesapofgas"
SAP_SHEET = "1.Daily SAP Gas"
P_PER_KWH_TO_GBP_PER_MWH = 10.0


def source_dir(version: str) -> Path:
    return data_dir() / "observed" / SOURCE_ID / version


def fetch(version: str) -> Path:
    """Download the newest SAP workbook listed on the ONS dataset page into ``version``."""
    import requests

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    page = session.get(SAP_PAGE, timeout=60)
    page.raise_for_status()
    links = re.findall(r'href="(/file\?uri=[^"]+\.xlsx)"', page.text)
    if not links:
        raise SystemExit(f"!! no .xlsx link on {SAP_PAGE}; the page layout may have changed")
    url = SITE + links[0]                     # the page lists the latest release first
    out_dir = source_dir(version) / "SAP_GAS"
    out = out_dir / url.rsplit("/", 1)[-1]
    if out.exists():
        print(f">> {out} already here")
        return out
    r = session.get(url, timeout=120)
    out_dir.mkdir(parents=True, exist_ok=True)
    if r.ok:
        out.write_bytes(r.content)
    with open(out_dir / "manifest.jsonl", "a") as f:
        f.write(json.dumps({"url": url, "status": r.status_code, "bytes": len(r.content),
                            "sha256": hashlib.sha256(r.content).hexdigest(),
                            "file": out.name if r.ok else None,
                            "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
    r.raise_for_status()
    (source_dir(version) / "SOURCE.yaml").write_text(
        "provider: Office for National Statistics (data from National Gas Transmission)\n"
        f"page: {SAP_PAGE}\n"
        "licence: Open Government Licence v3.0 (https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)\n"
        "attribution: \"Source: Office for National Statistics, from National Gas Transmission data\"\n"
        f"version: {version}\n"
        "fetched_by: src/esm/observed/ons.py (esm-fetch-ons)\n"
        "datasets:\n"
        "  SAP_GAS: daily System Average Price of gas, GB, p/kWh, gas day 05:00-05:00 UK time\n")
    print(f">> SAP_GAS -> {out} ({len(r.content):,} bytes)")
    return out


def _latest_workbook() -> Path:
    root = data_dir() / "observed" / SOURCE_ID
    books = sorted(root.glob("*/SAP_GAS/*.xlsx"), key=lambda p: (p.parts[-3], p.name))
    if not books:
        raise FileNotFoundError(f"no SAP workbook under {root}; run esm-fetch-ons")
    return books[-1]


def tidy_sap() -> pd.DataFrame:
    """Daily SAP from the newest workbook: columns date (gas day), value (GBP/MWh), source."""
    book = _latest_workbook()
    raw = pd.read_excel(book, SAP_SHEET, header=None)
    head = raw.index[raw[0].astype(str).str.strip().eq("Date")]
    if len(head) != 1:
        raise ValueError(f"{book}: no single 'Date' header row in sheet {SAP_SHEET!r}")
    table = raw.iloc[head[0] + 1:, :2].set_axis(["date", "p_per_kwh"], axis=1)
    table["date"] = pd.to_datetime(table["date"], errors="coerce")
    table["p_per_kwh"] = pd.to_numeric(table["p_per_kwh"], errors="coerce")
    table = table.dropna()
    if table["date"].duplicated().any():
        raise ValueError(f"{book}: repeated dates")
    return pd.DataFrame({"date": table["date"].dt.date.astype(str),
                         "value": table["p_per_kwh"].to_numpy() * P_PER_KWH_TO_GBP_PER_MWH,
                         "source": f"ons:SAP_GAS:{book.parts[-3]}"}).reset_index(drop=True)


def write_model_input(path: Path) -> None:
    """The daily price file PyPSA-GB reads (marginal_costs.daily_prices): date, gas (GBP/MWh_th), with its
    provenance beside it (<name>.source.yaml).

    Every day from the first to the last is required, so a gap stops here rather than in the model.
    """
    sap = tidy_sap()
    days = pd.date_range(sap["date"].min(), sap["date"].max()).strftime("%Y-%m-%d")
    gaps = days.difference(sap["date"])
    if len(gaps):
        raise SystemExit(f"!! SAP has {len(gaps)} missing day(s), first {gaps[0]}; not writing {path}")
    out = sap.rename(columns={"value": "gas"})[["date", "gas"]]
    out["gas"] = out["gas"].round(4)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)
    path.with_suffix(".source.yaml").write_text(
        f"# Provenance of {path.name} (written by esm-fetch-ons --model-input; do not edit by hand).\n"
        "gas: System Average Price of gas, GB, daily (gas day as calendar date), GBP/MWh_th = p/kWh x 10\n"
        f"source: {sap['source'].iloc[0]}\n"
        f"page: {SAP_PAGE}\n"
        "licence: Open Government Licence v3.0; Source: Office for National Statistics, from National Gas Transmission data\n"
        f"days: {out['date'].iloc[0]} .. {out['date'].iloc[-1]} ({len(out)})\n"
        "carbon: not given (the scenario's annual carbon price applies)\n")
    print(f">> {path}: {len(out):,} days, {out['date'].iloc[0]} .. {out['date'].iloc[-1]}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version", default=date.today().isoformat(), help="retrieval version (default today)")
    ap.add_argument("--no-fetch", action="store_true", help="use the workbooks already stored")
    ap.add_argument("--model-input", type=Path, help="also write the daily price file for PyPSA-GB here")
    args = ap.parse_args(argv)
    if not args.no_fetch:
        fetch(args.version)
    if args.model_input:
        write_model_input(args.model_input)


if __name__ == "__main__":
    sys.exit(main())
