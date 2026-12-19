"""ELEXON Insights API (BMRS): fetch raw responses, then load them as tidy tables.

Raw first. Every API response is stored exactly as received (gzipped JSON), one file per
request, with a manifest line recording the URL, parameters, HTTP status, record count and
sha256. Nothing is aggregated, renamed or resampled at fetch time, so any temporal resolution
(5 min, 30 min, 1 h, ...) can be built later from the same files, and every processing step is
in code (load_* / tidy_* below) where it can be reviewed.

Layout (ESM_DATA_DIR defaults to <repo>/data):
    $ESM_DATA_DIR/observed/elexon_bmrs/<version>/SOURCE.yaml
    $ESM_DATA_DIR/observed/elexon_bmrs/<version>/<dataset>/<from>_<to>.json.gz
    $ESM_DATA_DIR/observed/elexon_bmrs/<version>/<dataset>/manifest.jsonl

<version> is the retrieval start date (observed/README.md). A fetch is resumable: re-run with
the same --version and only missing chunks are requested.

Usage:
    esm-fetch-elexon 2019-01-01 2026-01-01                      # all datasets
    esm-fetch-elexon 2020-01-01 2021-01-01 -d FUELHH -d MID      # some datasets
    esm-fetch-elexon ... --version 2026-12-17                    # resume a version
    esm-fetch-elexon 2019-01-01 2026-01-01 --version V --qa-only  # coverage report only

Datasets (all checked against the live API on 2026-12-17; no API key needed):
    FUELHH    generation by fuel type, half-hourly, BM-metered units only (INT* signed, exports < 0)
    FUELINST  generation by fuel type, 5-minute instantaneous (same units as FUELHH)
    AGWS      actual wind and solar generation per type (B1630), half-hourly, incl. embedded estimates
    DEMAND    initial demand outturn INDO and ITSDO, half-hourly (non-stream endpoint; the INDO and
              ITSDO stream endpoints return 404)
    MID       market index price and volume per data provider (APXMIDP, N2EXMIDP), half-hourly
    SYSPRICE  system buy/sell prices and imbalance volumes (DISEBSP), one request per settlement day

Notes: AGWS accepts at most 7 days per request and DEMAND at most 28; for AGWS a 400 on a
clock-change range is retried day by day with settlementPeriodTo 50, 48, 46.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

import pandas as pd

API = "https://data.elexon.co.uk/bmrs/api/v1"
SOURCE_ID = "elexon_bmrs"
USER_AGENT = "esm-gb-fetch/0.1 (+research; python-requests)"


def data_dir() -> Path:
    root = Path(__file__).resolve().parents[3]
    return Path(os.environ.get("ESM_DATA_DIR", root / "data"))


def source_dir(version: str) -> Path:
    return data_dir() / "observed" / SOURCE_ID / version


# --------------------------------------------------------------------------------------------
# Dataset registry
# --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Dataset:
    name: str
    path: str                                   # endpoint path, may contain {day}
    params: Callable[[date, date], dict]        # inclusive [d0, d1] -> query parameters
    max_days: int                               # max days per request
    description: str
    per_day_fallback: bool = False              # on 400, retry one day at a time (AGWS)


def _iso(d: date) -> str:
    return d.isoformat()


def _z(d: date) -> str:
    return f"{d.isoformat()}T00:00Z"


DATASETS: dict[str, Dataset] = {d.name: d for d in [
    Dataset("FUELHH", "/datasets/FUELHH/stream",
            lambda a, b: {"settlementDateFrom": _iso(a), "settlementDateTo": _iso(b)},
            31, "Generation by fuel type, half-hourly (BM units)"),
    Dataset("FUELINST", "/datasets/FUELINST/stream",
            # publishDateTime window [a 00:00, b+1 00:00): records are keyed by publish time
            lambda a, b: {"publishDateTimeFrom": _z(a), "publishDateTimeTo": _z(b + timedelta(days=1))},
            7, "Generation by fuel type, 5-minute instantaneous (BM units)"),
    Dataset("AGWS", "/generation/actual/per-type/wind-and-solar",
            lambda a, b: {"from": _iso(a), "to": _iso(b), "settlementPeriodFrom": 1,
                          "settlementPeriodTo": 50, "format": "json"},
            7, "Actual wind and solar generation per type (B1630)", per_day_fallback=True),
    Dataset("DEMAND", "/demand/outturn",
            lambda a, b: {"settlementDateFrom": _iso(a), "settlementDateTo": _iso(b), "format": "json"},
            28, "Initial demand outturn INDO and ITSDO"),
    Dataset("MID", "/datasets/MID/stream",
            lambda a, b: {"from": _z(a), "to": _z(b + timedelta(days=1))},
            31, "Market index price and volume per provider"),
    Dataset("SYSPRICE", "/balancing/settlement/system-prices/{day}",
            lambda a, b: {"format": "json"},
            1, "System buy/sell prices (DISEBSP), per settlement day"),
]}


def chunks(start: date, end: date, max_days: int) -> Iterator[tuple[date, date]]:
    """Inclusive [d0, d1] chunks covering [start, end), never crossing a month boundary."""
    d = start
    while d < end:
        month_end = (d.replace(day=28) + timedelta(days=4)).replace(day=1)   # first of next month
        stop = min(end, month_end, d + timedelta(days=max_days))
        yield d, stop - timedelta(days=1)
        d = stop


# --------------------------------------------------------------------------------------------
# Fetch (raw)
# --------------------------------------------------------------------------------------------

class Fetcher:
    def __init__(self, version: str, pause: float = 0.1, retries: int = 5):
        import requests  # imported here so the loaders work without it

        self.version = version
        self.dir = source_dir(version)
        self.pause, self.retries = pause, retries
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT

    def request(self, path: str, params: dict) -> tuple[int, bytes, str]:
        """GET with retries on 429/5xx/network errors. Returns (status, body, final URL)."""
        import requests

        delay = 2.0
        for attempt in range(self.retries):
            try:
                r = self.session.get(API + path, params=params, timeout=120)
            except requests.RequestException as e:
                if attempt == self.retries - 1:
                    raise
                print(f"   network error ({e.__class__.__name__}), retrying in {delay:.0f}s", file=sys.stderr)
            else:
                if r.status_code not in (429, 500, 502, 503, 504):
                    time.sleep(self.pause)
                    return r.status_code, r.content, r.url
                if attempt == self.retries - 1:
                    return r.status_code, r.content, r.url
                print(f"   HTTP {r.status_code}, retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay *= 2
        raise RuntimeError("unreachable")

    def _store(self, ds: Dataset, d0: date, d1: date, status: int, body: bytes, url: str,
               params: dict, tag: str = "") -> int:
        out = self.dir / ds.name
        out.mkdir(parents=True, exist_ok=True)
        records = _records(json.loads(body)) if status == 200 else []
        name = f"{d0}_{d1}{tag}.json.gz"
        tmp = out / (name + ".part")
        with gzip.open(tmp, "wb") as f:
            f.write(body)
        tmp.replace(out / name)
        entry = {
            "file": name, "dataset": ds.name, "from": str(d0), "to": str(d1), "url": url,
            "params": params, "status": status, "records": len(records),
            "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
            "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        with open(out / "manifest.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
        return len(records)

    def done(self, ds: Dataset) -> set[tuple[str, str]]:
        """Chunks already fetched successfully (from the manifest)."""
        m = self.dir / ds.name / "manifest.jsonl"
        if not m.exists():
            return set()
        ok = set()
        for line in m.read_text().splitlines():
            e = json.loads(line)
            if e["status"] == 200 and (self.dir / ds.name / e["file"]).exists():
                ok.add((e["from"], e["to"]))
        return ok

    def fetch(self, ds: Dataset, start: date, end: date) -> None:
        have = self.done(ds)
        todo = [c for c in chunks(start, end, ds.max_days) if (str(c[0]), str(c[1])) not in have]
        print(f">> {ds.name}: {len(todo)} requests to make ({len(have)} chunks already here)")
        for i, (d0, d1) in enumerate(todo, 1):
            params = ds.params(d0, d1)
            path = ds.path.format(day=d0)
            status, body, url = self.request(path, params)
            if status == 200:
                n = self._store(ds, d0, d1, status, body, url, params)
                print(f"   [{i}/{len(todo)}] {d0}..{d1}: {n} records")
            elif status == 400 and ds.per_day_fallback and d0 != d1:
                print(f"   [{i}/{len(todo)}] {d0}..{d1}: HTTP 400, retrying day by day")
                for k in range((d1 - d0).days + 1):
                    day = d0 + timedelta(days=k)
                    if (str(day), str(day)) not in have:
                        self._fetch_day_fallback(ds, day)
            else:
                self._store(ds, d0, d1, status, body, url, params, tag=f".http{status}")
                print(f"!! [{i}/{len(todo)}] {d0}..{d1}: HTTP {status}: {body[:200]!r}", file=sys.stderr)

    def _fetch_day_fallback(self, ds: Dataset, day: date) -> None:
        for last in (50, 48, 46):
            params = {**ds.params(day, day), "settlementPeriodTo": last}
            status, body, url = self.request(ds.path, params)
            if status == 200:
                n = self._store(ds, day, day, status, body, url, params)
                print(f"      {day} (periods 1-{last}): {n} records")
                return
        self._store(ds, day, day, status, body, url, params, tag=f".http{status}")
        print(f"!!    {day}: HTTP {status} for every settlementPeriodTo", file=sys.stderr)

    def write_source(self, names: list[str], start: date, end: date) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / "SOURCE.yaml"
        import yaml

        meta = yaml.safe_load(p.read_text()) if p.exists() else {}
        meta.update({
            "source": SOURCE_ID,
            "provider": "Elexon",
            "url": API,
            "docs": "https://bmrs.elexon.co.uk/api-documentation",
            "licence": "Elexon BMRS data, BSC open data licence (check current terms)",
            "version": self.version,
            "fetched_by": "src/esm/observed/elexon.py (esm-fetch-elexon)",
            "notes": "Raw API responses, gzipped, one file per request; see <dataset>/manifest.jsonl "
                     "for URL, params, status, record count and sha256 of each.",
        })
        req = meta.setdefault("requests", [])
        req.append({"datasets": names, "from": str(start), "to_exclusive": str(end),
                    "started": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        p.write_text(yaml.safe_dump(meta, sort_keys=False))


def _records(payload) -> list:
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload if isinstance(payload, list) else []


# --------------------------------------------------------------------------------------------
# Load (raw -> records) and tidy (records -> canonical long table)
# --------------------------------------------------------------------------------------------

def latest_version() -> str:
    base = data_dir() / "observed" / SOURCE_ID
    versions = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.exists() else []
    if not versions:
        raise FileNotFoundError(f"No ELEXON data under {base}; run esm-fetch-elexon first")
    return versions[-1]


def load_raw(dataset: str, version: str | None = None) -> pd.DataFrame:
    """All records of a dataset as returned by the API, de-duplicated (latest publish wins)."""
    version = version or latest_version()
    d = source_dir(version) / dataset
    frames = []
    for f in sorted(d.glob("*.json.gz")):
        if ".http" in f.name:
            continue
        with gzip.open(f) as fh:
            recs = _records(json.load(fh))
        if recs:
            frames.append(pd.DataFrame(recs))
    if not frames:
        raise FileNotFoundError(f"No records for {dataset} in {d}")
    df = pd.concat(frames, ignore_index=True)
    df["startTime"] = pd.to_datetime(df["startTime"], utc=True)
    key = {"FUELHH": ["startTime", "fuelType"], "FUELINST": ["startTime", "fuelType"],
           "AGWS": ["startTime", "psrType"], "DEMAND": ["startTime"],
           "MID": ["startTime", "dataProvider"], "SYSPRICE": ["startTime"]}[dataset]
    order = "publishTime" if "publishTime" in df else ("createdDateTime" if "createdDateTime" in df else None)
    if order:
        df = df.sort_values(order)
    return df.drop_duplicates(key, keep="last").sort_values(key).reset_index(drop=True)


# ELEXON fuel types -> canonical carriers (esm.validation.quantities.CARRIERS)
FUEL_TO_CARRIER = {
    "CCGT": "gas_ccgt", "OCGT": "gas_ocgt", "COAL": "coal", "OIL": "oil", "NUCLEAR": "nuclear",
    "BIOMASS": "biomass", "NPSHYD": "hydro", "PS": "pumped_storage", "WIND": "wind_metered",
    "OTHER": "other",
}


def tidy_generation(dataset: str = "FUELHH", version: str | None = None) -> pd.DataFrame:
    """Generation by carrier (and interconnector flows) as a tidy long table, native resolution."""
    raw = load_raw(dataset, version)
    res = "PT30M" if dataset == "FUELHH" else "PT5M"
    gen = raw[~raw.fuelType.str.startswith("INT")]
    ic = raw[raw.fuelType.str.startswith("INT")]
    out = [
        pd.DataFrame({"time": gen.startTime, "quantity": "generation",
                      "carrier": gen.fuelType.map(FUEL_TO_CARRIER).fillna(gen.fuelType.str.lower()),
                      "region": "GB", "value": gen.generation.astype(float), "unit": "MW"}),
        pd.DataFrame({"time": ic.startTime, "quantity": "flow", "carrier": "interconnector",
                      "region": ic.fuelType, "value": ic.generation.astype(float), "unit": "MW"}),
    ]
    df = pd.concat(out, ignore_index=True)
    df["resolution"], df["source"] = res, f"{SOURCE_ID}/{dataset}"
    return df


def tidy_wind_solar(version: str | None = None) -> pd.DataFrame:
    raw = load_raw("AGWS", version)
    carrier = raw.psrType.map({"Wind Onshore": "wind_onshore", "Wind Offshore": "wind_offshore",
                               "Solar": "solar"})
    return pd.DataFrame({"time": raw.startTime, "quantity": "generation", "carrier": carrier,
                         "region": "GB", "value": raw.quantity.astype(float), "unit": "MW",
                         "resolution": "PT30M", "source": f"{SOURCE_ID}/AGWS"})


def tidy_demand(version: str | None = None) -> pd.DataFrame:
    raw = load_raw("DEMAND", version)
    parts = []
    for col, name in (("initialDemandOutturn", "national"), ("initialTransmissionSystemDemandOutturn", "transmission")):
        parts.append(pd.DataFrame({"time": raw.startTime, "quantity": "demand", "carrier": name,
                                   "region": "GB", "value": raw[col].astype(float), "unit": "MW"}))
    df = pd.concat(parts, ignore_index=True)
    df["resolution"], df["source"] = "PT30M", f"{SOURCE_ID}/DEMAND"
    return df


def tidy_price(version: str | None = None, provider: str = "APXMIDP") -> pd.DataFrame:
    """Market index price of one provider. Periods with zero volume have no price (dropped)."""
    raw = load_raw("MID", version)
    raw = raw[(raw.dataProvider == provider) & (raw.volume.astype(float) > 0)]
    return pd.DataFrame({"time": raw.startTime, "quantity": "price", "carrier": "wholesale",
                         "region": "GB", "value": raw.price.astype(float), "unit": "GBP/MWh",
                         "resolution": "PT30M", "source": f"{SOURCE_ID}/MID/{provider}"})


# --------------------------------------------------------------------------------------------
# Coverage (QA)
# --------------------------------------------------------------------------------------------

QA_KEYS = {"FUELHH": "fuelType", "FUELINST": None, "AGWS": "psrType", "DEMAND": None,
           "MID": "dataProvider", "SYSPRICE": None}


def expected_periods(start: date, end: date) -> pd.Series:
    """Settlement periods per GB settlement day (46/48/50 with clock changes)."""
    days = pd.date_range(start, end - timedelta(days=1), freq="D")
    loc = days.tz_localize("Europe/London")
    nxt = (days + pd.Timedelta(days=1)).tz_localize("Europe/London")
    return pd.Series(((nxt - loc) / pd.Timedelta("30min")).astype(int), index=days.date)


def coverage(version: str, start: date, end: date) -> pd.DataFrame:
    """Per dataset and settlement day: periods present vs expected. Gaps are reported, never filled."""
    exp = expected_periods(start, end)
    rows = []
    for ds, key in QA_KEYS.items():
        if ds == "FUELINST" or not (source_dir(version) / ds).exists():
            continue                     # FUELINST is 5-minute and keyed by publish time
        r = load_raw(ds, version)
        g = r.groupby(["settlementDate", key]).size().groupby(level=0).max() if key else r.groupby("settlementDate").size()
        g.index = pd.to_datetime(g.index).date
        got = g.reindex(exp.index).fillna(0).astype(int)
        rows.append(pd.DataFrame({"dataset": ds, "date": exp.index, "expected": exp.values, "present": got.values}))
    df = pd.concat(rows, ignore_index=True)
    df["missing"] = (df["expected"] - df["present"]).clip(lower=0)
    return df


# --------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("start", type=date.fromisoformat, help="first day (inclusive), YYYY-MM-DD")
    ap.add_argument("end", type=date.fromisoformat, help="last day (exclusive), YYYY-MM-DD")
    ap.add_argument("-d", "--dataset", action="append", choices=sorted(DATASETS),
                    help="dataset(s) to fetch (default: all)")
    ap.add_argument("--version", default=date.today().isoformat(),
                    help="version folder (default: today); reuse it to resume")
    ap.add_argument("--pause", type=float, default=0.1, help="seconds between requests")
    ap.add_argument("--qa-only", action="store_true", help="only write <version>/coverage.csv")
    a = ap.parse_args(argv)
    if a.qa_only:
        cov = coverage(a.version, a.start, a.end)
        cov.to_csv(source_dir(a.version) / "coverage.csv", index=False)
        print(cov.groupby("dataset")[["expected", "missing"]].sum().assign(
            short_days=cov[cov.missing > 0].groupby("dataset").size()).to_string())
        return
    names = a.dataset or list(DATASETS)
    f = Fetcher(a.version, pause=a.pause)
    print(f">> ELEXON -> {f.dir}  [{a.start} .. {a.end})")
    f.write_source(names, a.start, a.end)
    for n in names:
        f.fetch(DATASETS[n], a.start, a.end)
    cov = coverage(a.version, a.start, a.end)
    cov.to_csv(f.dir / "coverage.csv", index=False)
    print(">> coverage (gaps are kept, never filled):")
    print(cov.groupby("dataset")[["expected", "missing"]].sum().to_string())
    print(">> done")


if __name__ == "__main__":
    main()
