"""NESO data portal (CKAN datastore): fetch raw responses, then load them as tidy tables.

Raw first, as for ELEXON (elexon.py): every API page is stored exactly as received (gzipped
JSON) with a manifest line recording the URL, parameters, HTTP status, record count and sha256.

Layout (ESM_DATA_DIR defaults to <repo>/data):
    $ESM_DATA_DIR/observed/neso_portal/<version>/SOURCE.yaml
    $ESM_DATA_DIR/observed/neso_portal/<version>/<dataset>/page_<offset>.json.gz
    $ESM_DATA_DIR/observed/neso_portal/<version>/<dataset>/manifest.jsonl

<version> is the retrieval date. Each version is a full snapshot of the resource. Some resources
keep a rolling window (N2EX: five years), so rows drop off upstream: old versions are never
deleted, and the loaders merge all versions (the newest version wins where rows overlap).

Usage:
    esm-fetch-neso                       # all datasets, version = today
    esm-fetch-neso -d N2EX_DA            # one dataset

Datasets (checked against the live API on 2026-12-21; no API key needed):
    N2EX_DA   N2EX GB day-ahead auction price (Nord Pool), hourly, GBP/MWh, NESO Open Data Licence.
              Rolling five years: 2021-09-20 .. 2026-12-22 on 2026-12-21 (46,033 rows). Columns
              Date, Delivery Period ("HH:MM - HH:MM"), Price. The time base is not documented; it is
              UTC (checked 2026-12-21 against ELEXON MID, 2022-2025: clock-change days have 24 rows;
              read as UTC the summer evening peak falls at 18:00 UTC as in MID, read as UK local an
              hour early; summer hourly r with MID 0.958 as UTC, 0.951 as UK local).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from esm.observed.elexon import USER_AGENT, data_dir

API = "https://api.neso.energy/api/3/action"
SOURCE_ID = "neso_portal"
PAGE = 10_000


@dataclass(frozen=True)
class Dataset:
    name: str
    package: str          # CKAN package (dataset) id
    resource: str         # CKAN datastore resource id
    description: str


DATASETS = {d.name: d for d in [
    Dataset("N2EX_DA", "day-ahead-power-exchange-prices-nordpool", "4f27eea5-7038-4f73-9740-e3e4ad47c26a",
            "N2EX GB day-ahead price (Nord Pool), hourly, GBP/MWh"),
]}


def source_dir(version: str) -> Path:
    return data_dir() / "observed" / SOURCE_ID / version


def _get(session, action: str, params: dict, retries: int = 5) -> tuple[int, bytes, str]:
    import requests

    delay = 2.0
    for attempt in range(retries):
        try:
            r = session.get(f"{API}/{action}", params=params, timeout=120)
            if r.status_code not in (429, 500, 502, 503, 504) or attempt == retries - 1:
                return r.status_code, r.content, r.url
            print(f"   HTTP {r.status_code}, retrying in {delay:.0f}s", file=sys.stderr)
        except requests.RequestException as e:
            if attempt == retries - 1:
                raise
            print(f"   network error ({e.__class__.__name__}), retrying in {delay:.0f}s", file=sys.stderr)
        time.sleep(delay)
        delay *= 2
    raise RuntimeError("unreachable")


def fetch(ds: Dataset, version: str) -> int:
    """Download every row of the resource, one gzipped page per request. Returns the row count."""
    import requests

    out = source_dir(version) / ds.name
    out.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    status, body, url = _get(session, "package_show", {"id": ds.package})
    if status == 200:
        (out / "package.json").write_bytes(body)        # licence, description, resource metadata
    offset, total, rows = 0, None, 0
    while total is None or offset < total:
        params = {"resource_id": ds.resource, "limit": PAGE, "offset": offset, "sort": "_id asc"}
        status, body, url = _get(session, "datastore_search", params)
        name = f"page_{offset:07d}.json.gz" if status == 200 else f"page_{offset:07d}.http{status}.json.gz"
        with gzip.open(out / name, "wb") as f:
            f.write(body)
        res = json.loads(body).get("result", {}) if status == 200 else {}
        n = len(res.get("records", []))
        entry = {"file": name, "dataset": ds.name, "url": url, "params": params, "status": status,
                 "records": n, "total": res.get("total"), "sha256": hashlib.sha256(body).hexdigest(),
                 "bytes": len(body), "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        with open(out / "manifest.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
        if status != 200 or n == 0:
            if status != 200:
                print(f"!! {ds.name} offset {offset}: HTTP {status}", file=sys.stderr)
            break
        total = res["total"]
        rows += n
        offset += n
        print(f"   {ds.name}: {rows}/{total} rows")
        time.sleep(0.2)
    return rows


def write_source(version: str, names: list[str]) -> None:
    import yaml

    p = source_dir(version) / "SOURCE.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    meta = yaml.safe_load(p.read_text()) if p.exists() else {}
    meta.update({"source": SOURCE_ID, "provider": "National Energy System Operator (NESO)", "url": API,
                 "docs": "https://www.neso.energy/data-portal", "licence": "NESO Open Data Licence",
                 "version": version, "fetched_by": "src/esm/observed/neso.py (esm-fetch-neso)",
                 "notes": "Full snapshot of each resource; raw datastore_search pages, gzipped; see "
                          "<dataset>/manifest.jsonl. Rolling-window resources lose old rows upstream: "
                          "keep every version."})
    meta.setdefault("requests", []).append(
        {"datasets": names, "started": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    p.write_text(yaml.safe_dump(meta, sort_keys=False))


# --------------------------------------------------------------------------------------------
# Load (raw -> records) and tidy (records -> canonical long table)
# --------------------------------------------------------------------------------------------

def load_raw(dataset: str) -> pd.DataFrame:
    """All rows of a dataset across every version, newest version first, with a `version` column."""
    base = data_dir() / "observed" / SOURCE_ID
    frames = []
    for vdir in sorted((p for p in base.iterdir() if (p / dataset).is_dir()), reverse=True) if base.exists() else []:
        for f in sorted((vdir / dataset).glob("page_*.json.gz")):
            if ".http" in f.name:
                continue
            recs = json.loads(gzip.decompress(f.read_bytes()))["result"]["records"]
            frames.append(pd.DataFrame(recs).assign(version=vdir.name))
    if not frames:
        raise FileNotFoundError(f"No {dataset} under {base}; run esm-fetch-neso first")
    return pd.concat(frames, ignore_index=True)


def tidy_day_ahead(time_base: str = "UTC") -> pd.DataFrame:
    """N2EX day-ahead price as the canonical long table (time = period start, UTC).

    time_base: "Europe/London" or "UTC", the clock the Date and Delivery Period columns are in.
    UTC is the established base (module docstring); "Europe/London" is kept for the check.
    Rows in several versions are kept once (newest version); gaps are kept, never filled.
    """
    raw = load_raw("N2EX_DA").drop_duplicates(["Date", "Delivery Period"], keep="first")
    start = pd.to_datetime(raw["Date"] + " " + raw["Delivery Period"].str.slice(0, 5), format="%Y-%m-%d %H:%M")
    if time_base == "UTC":
        t = start.dt.tz_localize("UTC")
    else:
        t = start.dt.tz_localize(time_base, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    out = pd.DataFrame({"time": t, "quantity": "price", "carrier": "day_ahead_n2ex", "region": "GB",
                        "value": raw["Price"].astype(float), "unit": "GBP/MWh",
                        "source": f"{SOURCE_ID}:N2EX_DA@{time_base}"})
    return out.dropna(subset=["time"]).sort_values("time").reset_index(drop=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-d", "--dataset", action="append", choices=sorted(DATASETS),
                    help="dataset(s) to fetch (default: all)")
    ap.add_argument("--version", default=date.today().isoformat(), help="version folder (default: today)")
    a = ap.parse_args(argv)
    names = a.dataset or list(DATASETS)
    if any((source_dir(a.version) / n / "manifest.jsonl").exists() for n in names):
        sys.exit(f"!! version {a.version} already holds {names}; snapshots are not overwritten")
    print(f">> NESO portal -> {source_dir(a.version)}")
    write_source(a.version, names)
    for n in names:
        print(f">> {n}: {fetch(DATASETS[n], a.version)} rows")
    print(">> done")


if __name__ == "__main__":
    main()
