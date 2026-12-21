"""Modo Energy API: fetch raw responses, then load them as tidy tables.

Raw first, as for ELEXON (elexon.py) and NESO (neso.py): every API page is stored exactly as
received (gzipped JSON), one file per request, with a manifest line recording the URL (no key),
parameters, HTTP status, record count and sha256. Nothing is renamed or resampled at fetch time.

Layout (ESM_DATA_DIR defaults to <repo>/data):
    $ESM_DATA_DIR/observed/modo_energy/<version>/SOURCE.yaml
    $ESM_DATA_DIR/observed/modo_energy/<version>/<dataset>/<from>_<to>_o<offset>.json.gz
    $ESM_DATA_DIR/observed/modo_energy/<version>/<dataset>/manifest.jsonl

<version> is the retrieval start date. A fetch is resumable: re-run with the same --version and
only pages not yet fetched (status 200, file present) are requested.

Authentication: the API key is read from the environment variable MODO_API_KEY (keep it in the
gitignored .env) and sent as the `X-Token` header (docs/authorization). It is never written to
disk or printed; stored URLs carry no key. Get the token at https://modoenergy.com/profile/developers
(signed in to a Modo account).

Usage:
    set -a; source .env; set +a                                   # exports MODO_API_KEY
    esm-fetch-modo 2021-01-01 2026-01-01                          # all datasets
    esm-fetch-modo 2021-01-01 2026-01-01 -d EPEX_DA_HH -d N2EX_DA  # some datasets
    esm-fetch-modo ... --version 2026-12-21                       # resume a version

API facts from the docs (https://developers.modoenergy.com, read 2026-12-21; NOT yet checked
against the live API, no key was available):
    Base URL https://api.modoenergy.com/pub/v1 (OpenAPI `servers`; docs/getting-started). Every
    endpoint is GET with required date_from/date_to, optional limit (1..10000) and offset; the
    response is {"count", "next", "previous", "results": [...]}. Rate limit: "1000 requests per
    minute" (OpenAPI info). Status codes per docs/errors: 401 bad token, 403 subscription lacks
    the dataset, 429 too many requests.
    Most endpoints also take timezone (UTC, Europe/London, ...) "for the query and returned data";
    the default is "shown in the information table", which the docs do not show. We always send
    timezone=UTC where it is documented, so chunks are UTC days and times come back in UTC.

Datasets (paths from the API reference pages, developers.modoenergy.com/reference/<page>):
    EPEX_DA_HH       EPEX GB day-ahead 30-minute auction (15:30 D-1), price GBP/MWh, volume MWh,
                     settlement_period; start_time = period start in UTC (docs/epex-auction-data).
                     Data Pro subscription (docs/wholesale-power-prices).
    EPEX_DA_HOURLY   EPEX GB day-ahead 60-minute auction (09:20 D-1), hourly; same fields without
                     settlement_period. Data Pro.
    N2EX_DA          Nord Pool N2EX GB day-ahead hourly auction (09:50 D-1): start_time, end_time,
                     price, currency, country, price_unit. date_from/date_to are date-times. The
                     reference page's description ("clearing price details of all block orders")
                     looks copied from another endpoint: unverified what rows it returns. Data Pro.
    EPEX_IDA1        EPEX GB intraday auction IDA1 (17:30 UTC D-1), half-hourly. Data Pro.
    EPEX_IDA2        EPEX GB intraday auction IDA2 (08:00 UTC on the day), half-hourly, 11:00-23:00
                     delivery only. Path /gb/epex/intra-day/d as the docs give it (not "d2").
    EPEX_ID_RPD      Continuous intraday reference price RPD (products up to 4 h, volume weighted),
                     per half hour, calculated live by Modo; rpd GBP/MWh, volume; start_time UTC.
    EPEX_ID_RPD_HH   Continuous intraday RPD HH (half-hour products only), per half hour, by Modo.
    EPEX_ID_OHLC     Continuous intraday open/high/low/close of half-hour products, by Modo.
    EPEX_ID_RPD_EOD  EPEX's own end-of-day RPD and RPD HH per half hour (delivery_start/_end);
                     date_from/date_to are date-times.
    Not fetched: Modo's live NIV and system price (its own estimates, deprecated upstream) and
    ELEXON DISEBSP (official, free from ELEXON BMRS directly).

Unverified (TODO, check on the first real fetch): whether date_to is inclusive (the OHLC/RPD
examples use date_from == date_to for one day, which suggests inclusive); the default timezone;
the N2EX response fields; history start of each dataset; how
settlement periods 1-50/46 on clock-change days appear. To be safe against either reading of
date_to, each request asks for [from, to + 1 day) and the loaders drop the duplicate rows.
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
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pandas as pd

from esm.observed.elexon import USER_AGENT, data_dir

API = "https://api.modoenergy.com/pub/v1"
SOURCE_ID = "modo_energy"
DOCS = "https://developers.modoenergy.com"
KEY_ENV = "MODO_API_KEY"
PAGE = 10_000                                   # documented maximum of `limit`


def source_dir(version: str) -> Path:
    return data_dir() / "observed" / SOURCE_ID / version


# --------------------------------------------------------------------------------------------
# Dataset registry
# --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Dataset:
    name: str
    path: str                                   # endpoint path under API
    params: Callable[[date, date], dict]        # inclusive [d0, d1] -> query parameters
    max_days: int                               # days per request (not documented by Modo; see note)
    description: str
    docs: str                                   # reference page
    key: tuple[str, ...] | None = None          # columns identifying a row (None: whole row)


def _dates(tz: bool = True) -> Callable[[date, date], dict]:
    """date_from/date_to as yyyy-mm-dd; date_to one day past d1 (inclusivity unverified)."""
    def f(a: date, b: date) -> dict:
        p = {"date_from": a.isoformat(), "date_to": (b + timedelta(days=1)).isoformat()}
        return {**p, "timezone": "UTC"} if tz else p
    return f


def _datetimes(a: date, b: date) -> dict:
    """date_from/date_to as yyyy-mm-ddThh:mm:ss, [a 00:00, b+1 00:00) in UTC."""
    return {"date_from": f"{a.isoformat()}T00:00:00",
            "date_to": f"{(b + timedelta(days=1)).isoformat()}T00:00:00", "timezone": "UTC"}


# max_days: Modo documents no range limit; chunks are kept to a month so that one page
# (limit 10000) normally holds a whole chunk (half-hourly: 31 x 50 = 1550 rows).
DATASETS: dict[str, Dataset] = {d.name: d for d in [
    Dataset("EPEX_DA_HH", "/gb/epex/day-ahead/hh", _dates(), 31,
            "EPEX GB day-ahead 30-minute auction, price GBP/MWh and volume MWh",
            f"{DOCS}/reference/epex-da-half-hourly", ("start_time",)),
    Dataset("EPEX_DA_HOURLY", "/gb/epex/day-ahead/hourly", _dates(), 31,
            "EPEX GB day-ahead 60-minute auction, price GBP/MWh and volume MWh",
            f"{DOCS}/reference/epex-da-hourly", ("start_time",)),
    Dataset("N2EX_DA", "/gb/n2ex/day-ahead-hourly/prices", _datetimes, 31,
            "Nord Pool N2EX GB day-ahead hourly auction price",
            f"{DOCS}/reference/n2ex-gb-prices", ("start_time",)),
    Dataset("EPEX_IDA1", "/gb/epex/intra-day/d1", _dates(), 31,
            "EPEX GB intraday auction IDA1 (17:30 UTC D-1), half-hourly",
            f"{DOCS}/reference/epex-ida1-results", ("start_time",)),
    Dataset("EPEX_IDA2", "/gb/epex/intra-day/d", _dates(), 31,
            "EPEX GB intraday auction IDA2 (08:00 UTC on the day), half-hourly, 11:00-23:00",
            f"{DOCS}/reference/epex-ida2-results", ("start_time",)),
    Dataset("EPEX_ID_RPD", "/gb/epex/intra-day/rpd", _dates(), 31,
            "EPEX GB continuous intraday RPD index (products up to 4 h), half-hourly, by Modo",
            f"{DOCS}/reference/epex-live-continuous-intraday-reference-price", ("start_time",)),
    Dataset("EPEX_ID_RPD_HH", "/gb/epex/intra-day/rpd-hh", _dates(), 31,
            "EPEX GB continuous intraday RPD HH index (half-hour products), half-hourly, by Modo",
            f"{DOCS}/reference/epex-live-continuous-intraday-reference-price-hh", ("start_time",)),
    Dataset("EPEX_ID_OHLC", "/gb/epex/intra-day/ohlc", _dates(), 31,
            "EPEX GB continuous intraday OHLC of half-hour products, half-hourly, by Modo",
            f"{DOCS}/reference/epex-live-continuous-intraday-ohlc", ("start_time",)),
    Dataset("EPEX_ID_RPD_EOD", "/gb/epex/intra-day/rpd-eod", _datetimes, 31,
            "EPEX GB continuous intraday RPD and RPD HH, end-of-day values from EPEX",
            f"{DOCS}/reference/epex-intraday-reference-price-eod", ("delivery_start",)),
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

def api_key() -> str:
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        sys.exit(f"!! {KEY_ENV} is not set. Copy your token from https://modoenergy.com/profile/developers "
                 f"into the gitignored .env as {KEY_ENV}=..., then `set -a; source .env; set +a`.")
    return key


_SECRET_PARAMS = {"token", "x-token", "x_token", "api_key", "apikey", "key"}


def _clean_url(url: str) -> str:
    """The URL without any key-like query parameter (the key travels in a header anyway)."""
    s = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if k.lower() not in _SECRET_PARAMS]
    return urlunsplit((s.scheme, s.netloc, s.path, urlencode(q), s.fragment))


class Fetcher:
    def __init__(self, version: str, key: str, pause: float = 0.1, retries: int = 5):
        import requests  # imported here so the loaders work without it

        self.version = version
        self.dir = source_dir(version)
        self.pause, self.retries = pause, retries
        self._key = key.encode()
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.session.headers["X-Token"] = key

    def request(self, path: str, params: dict) -> tuple[int, bytes, str]:
        """GET with retries on 429/5xx/network errors. Returns (status, body, URL without key)."""
        import requests

        delay = 2.0
        for attempt in range(self.retries):
            try:
                r = self.session.get(API + path, params=params, timeout=120)
            except requests.RequestException as e:
                if attempt == self.retries - 1:
                    raise RuntimeError(f"network error on {path}: {e.__class__.__name__}") from None
                print(f"   network error ({e.__class__.__name__}), retrying in {delay:.0f}s", file=sys.stderr)
            else:
                if r.status_code not in (429, 500, 502, 503, 504) or attempt == self.retries - 1:
                    time.sleep(self.pause)
                    return r.status_code, r.content, _clean_url(r.url)
                print(f"   HTTP {r.status_code}, retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay *= 2
        raise RuntimeError("unreachable")

    def _store(self, ds: Dataset, d0: date, d1: date, offset: int, status: int, body: bytes,
               url: str, params: dict) -> tuple[int, int | None]:
        out = self.dir / ds.name
        out.mkdir(parents=True, exist_ok=True)
        redacted = self._key in body                     # never write the key, even if echoed
        if redacted:
            body = body.replace(self._key, b"<redacted>")
        payload = json.loads(body) if status == 200 else {}
        records = _records(payload)
        count = payload.get("count") if isinstance(payload, dict) else None
        tag = "" if status == 200 else f".http{status}"
        name = f"{d0}_{d1}_o{offset:07d}{tag}.json.gz"
        tmp = out / (name + ".part")
        with gzip.open(tmp, "wb") as f:
            f.write(body)
        tmp.replace(out / name)
        entry = {
            "file": name, "dataset": ds.name, "from": str(d0), "to": str(d1), "offset": offset,
            "url": url, "params": params, "status": status, "records": len(records), "count": count,
            "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
            "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if redacted:
            entry["redacted"] = True
        with open(out / "manifest.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
        return len(records), count

    def done(self, ds: Dataset) -> dict[tuple[str, str, int], tuple[int, int | None]]:
        """Pages already fetched successfully: (from, to, offset) -> (records, count)."""
        m = self.dir / ds.name / "manifest.jsonl"
        if not m.exists():
            return {}
        ok = {}
        for line in m.read_text().splitlines():
            e = json.loads(line)
            if e["status"] == 200 and (self.dir / ds.name / e["file"]).exists():
                ok[(e["from"], e["to"], e["offset"])] = (e["records"], e["count"])
        return ok

    def fetch(self, ds: Dataset, start: date, end: date) -> None:
        have = self.done(ds)
        todo = list(chunks(start, end, ds.max_days))
        print(f">> {ds.name}: {len(todo)} chunks ({len(have)} pages already here)")
        for i, (d0, d1) in enumerate(todo, 1):
            offset, rows = 0, 0
            while True:
                hit = have.get((str(d0), str(d1), offset))
                if hit:
                    n, count = hit
                else:
                    params = {**ds.params(d0, d1), "limit": PAGE, "offset": offset}
                    status, body, url = self.request(ds.path, params)
                    if status != 200:
                        self._store(ds, d0, d1, offset, status, body, url, params)
                        msg = body[:200].replace(self._key, b"<redacted>")
                        print(f"!! [{i}/{len(todo)}] {d0}..{d1} offset {offset}: HTTP {status}: {msg!r}",
                              file=sys.stderr)
                        if status == 401:
                            sys.exit(f"!! HTTP 401: {KEY_ENV} was rejected; check the token")
                        if status == 403:
                            print(f"!! {ds.name}: HTTP 403, the subscription does not cover this dataset; "
                                  "skipping it", file=sys.stderr)
                            return
                        break
                    n, count = self._store(ds, d0, d1, offset, status, body, url, params)
                rows += n
                offset += n
                if n == 0 or count is None or offset >= count:
                    break
            print(f"   [{i}/{len(todo)}] {d0}..{d1}: {rows} records")

    def write_source(self, names: list[str], start: date, end: date) -> None:
        import yaml

        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / "SOURCE.yaml"
        meta = yaml.safe_load(p.read_text()) if p.exists() else {}
        meta.update({
            "source": SOURCE_ID,
            "provider": "Modo Energy",
            "url": API,
            "docs": f"{DOCS}/docs/getting-started",
            "datasets_docs": {n: DATASETS[n].docs for n in names},
            # As stated by Modo. The OpenAPI `info` block of every reference page reads
            # license "BSD License", termsOfService https://www.google.com/policies/terms/,
            # which looks like template boilerplate rather than data terms.
            # TODO: confirm the data licence / redistribution terms with Modo.
            "licence": "Not stated for the data. OpenAPI info: license 'BSD License', termsOfService "
                       "https://www.google.com/policies/terms/ (looks like boilerplate). Wholesale "
                       "auction endpoints are 'Available to Data Pro users' (docs/wholesale-power-prices). Website terms (modoenergy.com/website-terms-of-service) and the UK MSA (modoenergy.com/masterservicesagreement-uk, cl. 3) allow internal use during the subscription only and forbid storing in databases, mirroring, derivative works and republication without written consent. Do not redistribute; local storage needs Modo's written permission or a subscription agreement that allows it. Treat as not redistributable "
                       "until confirmed.",
            "version": self.version,
            "fetched_by": "src/esm/observed/modo.py (esm-fetch-modo)",
            "notes": "Raw API pages, gzipped, one file per request; see <dataset>/manifest.jsonl for "
                     "URL (no key), params, status, record count and sha256. Requests ask for "
                     "[from, to + 1 day) with timezone=UTC where documented; chunk overlaps are "
                     "dropped by the loaders. Auth: X-Token header from $MODO_API_KEY.",
        })
        meta.setdefault("requests", []).append(
            {"datasets": names, "from": str(start), "to_exclusive": str(end),
             "started": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        p.write_text(yaml.safe_dump(meta, sort_keys=False))


def _records(payload) -> list:
    if isinstance(payload, dict) and "results" in payload:
        return payload["results"] or []
    return payload if isinstance(payload, list) else []


# --------------------------------------------------------------------------------------------
# Load (raw -> records) and tidy (records -> canonical long table)
# --------------------------------------------------------------------------------------------

def latest_version(dataset: str | None = None) -> str:
    base = data_dir() / "observed" / SOURCE_ID
    versions = sorted(p.name for p in base.iterdir()
                      if p.is_dir() and (dataset is None or (p / dataset).is_dir())) if base.exists() else []
    if not versions:
        raise FileNotFoundError(f"No Modo data{' for ' + dataset if dataset else ''} under {base}; "
                                "run esm-fetch-modo first")
    return versions[-1]


def load_raw(dataset: str, version: str | None = None) -> pd.DataFrame:
    """All records of a dataset as returned by the API, de-duplicated (chunk overlaps)."""
    ds = DATASETS[dataset]
    version = version or latest_version(dataset)
    d = source_dir(version) / dataset
    frames = []
    for f in sorted(d.glob("*.json.gz")):
        if ".http" in f.name:
            continue
        recs = _records(json.loads(gzip.decompress(f.read_bytes())))
        if recs:
            frames.append(pd.DataFrame(recs))
    if not frames:
        raise FileNotFoundError(f"No records for {dataset} in {d}")
    df = pd.concat(frames, ignore_index=True)
    for col in ("start_time", "end_time", "delivery_start", "delivery_end"):
        if col in df:
            df[col] = pd.to_datetime(df[col], utc=True)   # documented as UTC; naive -> UTC
    key = [k for k in (ds.key or ()) if k in df] or None
    if key is None:
        df = df.loc[~df.astype(str).duplicated()]
    else:
        df = df.drop_duplicates(key, keep="last")
    return df.sort_values(key or list(df.columns[:1])).reset_index(drop=True)


# dataset -> canonical carrier (cf. neso.tidy_day_ahead: day_ahead_n2ex)
DAY_AHEAD = {"EPEX_DA_HH": "day_ahead_epex_hh", "EPEX_DA_HOURLY": "day_ahead_epex_hourly",
             "N2EX_DA": "day_ahead_n2ex"}
_UNITS = {"GBP per MWh": "GBP/MWh", "GBP/MWh": "GBP/MWh"}


def tidy_day_ahead(dataset: str = "EPEX_DA_HH", version: str | None = None) -> pd.DataFrame:
    """Day-ahead auction price as the canonical long table (time = period start, UTC).

    dataset: EPEX_DA_HH, EPEX_DA_HOURLY or N2EX_DA. Periods without a price are dropped (they
    stay gaps); nothing is filled or resampled.
    """
    if dataset not in DAY_AHEAD:
        raise ValueError(f"{dataset} is not a day-ahead dataset; choose from {sorted(DAY_AHEAD)}")
    raw = load_raw(dataset, version)
    raw = raw[raw["price"].notna()]
    units = set(raw["price_unit"].dropna().unique()) if "price_unit" in raw else set()
    unknown = units - set(_UNITS)
    if unknown:   # TODO: N2EX price_unit values are not documented; extend _UNITS once seen
        raise ValueError(f"{dataset}: unexpected price_unit {sorted(unknown)}")
    out = pd.DataFrame({"time": raw["start_time"], "quantity": "price", "carrier": DAY_AHEAD[dataset],
                        "region": "GB", "value": raw["price"].astype(float), "unit": "GBP/MWh",
                        "source": f"{SOURCE_ID}:{dataset}"})
    return out.sort_values("time").reset_index(drop=True)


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
    ap.add_argument("--pause", type=float, default=0.1,
                    help="seconds between requests (documented limit: 1000 requests/minute)")
    a = ap.parse_args(argv)
    if a.end <= a.start:
        ap.error("END must be after START (END is exclusive)")
    key = api_key()
    names = a.dataset or list(DATASETS)
    f = Fetcher(a.version, key, pause=a.pause)
    print(f">> Modo Energy -> {f.dir}  [{a.start} .. {a.end})")
    f.write_source(names, a.start, a.end)
    for n in names:
        f.fetch(DATASETS[n], a.start, a.end)
    print(">> done (gaps are kept, never filled)")


if __name__ == "__main__":
    main()
