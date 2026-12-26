"""Ember: European day-ahead prices (public files) and monthly capacity and generation (API), fetched raw.

Raw first, as for ELEXON (elexon.py): files and API responses are stored exactly as received, with a manifest
line recording the URL, HTTP status, bytes and sha256. The API key is read from EMBER_API_KEY (.env) and never
written: the manifest records the URL without it.

Layout (ESM_DATA_DIR defaults to <repo>/data):
    $ESM_DATA_DIR/observed/ember/<version>/SOURCE.yaml
    $ESM_DATA_DIR/observed/ember/<version>/<dataset>/<file>
    $ESM_DATA_DIR/observed/ember/<version>/<dataset>/manifest.jsonl

Usage:
    esm-fetch-ember                          # all datasets, version = today
    esm-fetch-ember -d PRICE_HOURLY

Datasets (checked 2026-12-26):
    PRICE_HOURLY   European wholesale day-ahead prices, hourly, a compiled file and one per country (zip,
                   ~43 MB). Ember compiles them from ENTSO-E, EMR (GB) and SEMOpx (Ireland); gaps are
                   interpolated by Ember. https://ember-energy.org/data/european-wholesale-electricity-price-data/
    CAPACITY_GB    installed capacity by technology, monthly, United Kingdom (API /installed-capacity/monthly)
    GENERATION_GB  generation by fuel, monthly, United Kingdom (API /electricity-generation/monthly)
Licence: CC BY 4.0 (Ember).

Neighbouring prices are observed inputs for historical runs with free interconnector flows (the model takes
foreign prices as given and chooses flows); GB monthly capacity and generation are reference totals for checks.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from esm.observed.elexon import USER_AGENT, data_dir

SOURCE_ID = "ember"
API = "https://api.ember-energy.org/v1"
FILES = "https://files.ember-energy.org/public-downloads/price/outputs"


@dataclass(frozen=True)
class Dataset:
    name: str
    url: str
    params: dict
    file: str
    description: str


DATASETS = {d.name: d for d in [
    Dataset("PRICE_HOURLY", f"{FILES}/european_wholesale_electricity_price_data_hourly.zip", {},
            "european_wholesale_electricity_price_data_hourly.zip", "European day-ahead prices, hourly"),
    Dataset("CAPACITY_GB", f"{API}/installed-capacity/monthly",
            {"entity_code": "GBR", "start_date": "2015-01", "end_date": "2026-12"}, "capacity_gbr_monthly.json",
            "Installed capacity by technology, monthly, United Kingdom"),
    Dataset("GENERATION_GB", f"{API}/electricity-generation/monthly",
            {"entity_code": "GBR", "start_date": "2015-01", "end_date": "2026-12"}, "generation_gbr_monthly.json",
            "Generation by fuel, monthly, United Kingdom"),
]}


def source_dir(version: str) -> Path:
    return data_dir() / "observed" / SOURCE_ID / version


def _api_key() -> str:
    key = os.environ.get("EMBER_API_KEY")
    if not key:
        env = Path(__file__).resolve().parents[3] / ".env"
        if env.exists():
            for line in env.read_text().splitlines():
                if line.startswith("EMBER_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("!! EMBER_API_KEY is not set (.env)")
    return key


def fetch(ds: Dataset, version: str) -> int:
    import requests

    params = dict(ds.params)
    if ds.url.startswith(API):
        params["api_key"] = _api_key()
    r = requests.get(ds.url, params=params, headers={"User-Agent": USER_AGENT}, timeout=600)
    out = source_dir(version) / ds.name
    out.mkdir(parents=True, exist_ok=True)
    if r.status_code == 200:
        tmp = out / (ds.file + ".part")
        tmp.write_bytes(r.content)
        tmp.replace(out / ds.file)
    entry = {"file": ds.file, "dataset": ds.name, "url": ds.url, "params": ds.params, "status": r.status_code,
             "sha256": hashlib.sha256(r.content).hexdigest(), "bytes": len(r.content),
             "last_modified": r.headers.get("last-modified"),
             "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    with open(out / "manifest.jsonl", "a") as f:
        f.write(json.dumps(entry) + "\n")
    if r.status_code != 200:
        print(f"!! {ds.name}: HTTP {r.status_code}: {r.text[:200]}", file=sys.stderr)
    return r.status_code


def write_source(version: str, names: list[str]) -> None:
    import yaml

    p = source_dir(version) / "SOURCE.yaml"
    meta = yaml.safe_load(p.read_text()) if p.exists() else {}
    meta.update({"source": SOURCE_ID, "provider": "Ember", "url": "https://ember-energy.org/data/",
                 "licence": "CC BY 4.0", "version": version, "fetched_by": "src/esm/observed/ember.py (esm-fetch-ember)",
                 "notes": "Raw files and API responses; the API key is not recorded. Prices compiled by Ember from "
                          "ENTSO-E, EMR and SEMOpx, gaps interpolated by Ember."})
    meta.setdefault("requests", []).append({"datasets": names, "started": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(meta, sort_keys=False))


def latest_version(dataset: str) -> str:
    base = data_dir() / "observed" / SOURCE_ID
    v = sorted(p.name for p in base.iterdir() if (p / dataset / "manifest.jsonl").exists()) if base.exists() else []
    if not v:
        raise FileNotFoundError(f"No Ember {dataset} under {base}; run esm-fetch-ember first")
    return v[-1]


def load_prices(countries: list[str] | None = None, version: str | None = None) -> pd.DataFrame:
    """Hourly day-ahead prices, long table: time (UTC), country, value (as published, EUR/MWh unless stated)."""
    version = version or latest_version("PRICE_HOURLY")
    z = zipfile.ZipFile(source_dir(version) / "PRICE_HOURLY" / DATASETS["PRICE_HOURLY"].file)
    frames = []
    for name in z.namelist():
        if not name.endswith(".csv") or "all_countries" in name.lower():
            continue
        df = pd.read_csv(io.BytesIO(z.read(name)))
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    return df if countries is None else df[df.iloc[:, 0].isin(countries)]


def load_api(dataset: str, version: str | None = None) -> pd.DataFrame:
    version = version or latest_version(dataset)
    return pd.DataFrame(json.loads((source_dir(version) / dataset / DATASETS[dataset].file).read_text())["data"])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-d", "--dataset", action="append", choices=sorted(DATASETS))
    ap.add_argument("--version", default=date.today().isoformat())
    a = ap.parse_args(argv)
    names = a.dataset or list(DATASETS)
    write_source(a.version, names)
    for n in names:
        print(f">> {n}: HTTP {fetch(DATASETS[n], a.version)}")


if __name__ == "__main__":
    main()
