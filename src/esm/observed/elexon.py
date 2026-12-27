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
    PN        physical notifications per BM unit: each unit's own schedule at gate closure, before the
              system operator's balancing actions (MW at the start and end of each segment)
    MELS      maximum export limits per BM unit: declared available capacity, with each revision
              (notificationTime); the latest notification for a period is the one in force
    PN and MELS are fetched for the units in UNIT_FUELS only (bmUnit filter, 40 units a request): the
    units of those fuels in the current BM unit register (reference/bmunits/all, stored as
    <version>/REF_BMU/) plus the GB thermal units of the JRC Open Power Plants Database (2018), which
    keeps units closed since (Cottam, Aberthaw B, Fiddler's Ferry). The list is frozen per version in
    <dataset>/units.json so a resumed fetch asks for the same batches.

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
    per_unit: bool = False                      # bmUnit-filtered, batched over the units of unit_fuels
    unit_fuels: tuple = ()                      # ELEXON fuel types whose units a per-unit dataset covers
    elexon_ids: bool = False                    # bmUnit filter takes ELEXON ids (T_...), not National Grid ids


def _iso(d: date) -> str:
    return d.isoformat()


def _z(d: date) -> str:
    return f"{d.isoformat()}T00:00Z"


# Fuels whose BM units PN and MELS are fetched for (ELEXON fuel types).
UNIT_FUELS = ("CCGT", "OCGT", "COAL", "OIL", "NUCLEAR", "BIOMASS", "PS", "NPSHYD")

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
    Dataset("PN", "/datasets/PN/stream",
            lambda a, b: {"from": _z(a), "to": _z(b + timedelta(days=1))},
            7, "Physical notifications per BM unit (UNIT_FUELS units)", per_unit=True, unit_fuels=UNIT_FUELS),
    Dataset("PN_WIND", "/datasets/PN/stream",
            lambda a, b: {"from": _z(a), "to": _z(b + timedelta(days=1))},
            7, "Physical notifications of wind BM units", per_unit=True, unit_fuels=("WIND",)),
    Dataset("MELS", "/datasets/MELS/stream",
            lambda a, b: {"from": _z(a), "to": _z(b + timedelta(days=1))},
            7, "Maximum export limits per BM unit (UNIT_FUELS units)", per_unit=True, unit_fuels=UNIT_FUELS),
    Dataset("B1610", "/datasets/B1610/stream",
            # settlementDateTo returns only period 1 of that day, so ask for the day after b (overlap deduplicated)
            lambda a, b: {"settlementDateFrom": _iso(a), "settlementDateTo": _iso(b + timedelta(days=1))},
            7, "Metered generation per BM unit (B1610), UNIT_FUELS and wind units", per_unit=True,
            unit_fuels=UNIT_FUELS + ("WIND",), elexon_ids=True),
    Dataset("BOALF_WIND", "/datasets/BOALF/stream",
            lambda a, b: {"from": _z(a), "to": _z(b + timedelta(days=1))},
            7, "Bid-offer acceptances of wind BM units", per_unit=True, unit_fuels=("WIND",)),
    Dataset("BOALF", "/datasets/BOALF/stream",
            lambda a, b: {"from": _z(a), "to": _z(b + timedelta(days=1))},
            7, "Bid-offer acceptances per BM unit (UNIT_FUELS units)", per_unit=True, unit_fuels=UNIT_FUELS),
]}

UNIT_BATCH = 40
JRC_FUEL = {"Fossil Gas": "CCGT", "Fossil Hard coal": "COAL", "Fossil Oil": "OIL"}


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
               params: dict, tag: str = "", batch: int | None = None) -> int:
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
        if batch is not None:
            entry["batch"] = batch
        with open(out / "manifest.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
        return len(records)

    def done(self, ds: Dataset) -> set[tuple]:
        """Chunks (and unit batches) already fetched successfully (from the manifest)."""
        m = self.dir / ds.name / "manifest.jsonl"
        if not m.exists():
            return set()
        ok = set()
        for line in m.read_text().splitlines():
            e = json.loads(line)
            if e["status"] == 200 and (self.dir / ds.name / e["file"]).exists():
                ok.add((e["from"], e["to"]) + ((e["batch"],) if "batch" in e else ()))
        return ok

    def units(self, ds: Dataset) -> list[str]:
        """The BM units of the dataset's unit_fuels (ELEXON or National Grid ids as its filter takes), frozen in
        <dataset>/units.json on first use."""
        frozen = self.dir / ds.name / "units.json"
        if frozen.exists():
            return json.loads(frozen.read_text())
        ref = self.dir / "REF_BMU" / "bmunits_all.json.gz"
        if not ref.exists():
            status, body, url = self.request("/reference/bmunits/all", {})
            if status != 200:
                raise RuntimeError(f"BM unit register: HTTP {status}")
            ref.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(ref, "wb") as f:
                f.write(body)
        reg = bmu_fuels(self.version).loc[lambda m: m.fuel.isin(ds.unit_fuels)]
        units = set(reg.elexon_id) if ds.elexon_ids else set(reg.index)
        frozen.parent.mkdir(parents=True, exist_ok=True)
        frozen.write_text(json.dumps(sorted(units)))
        return sorted(units)

    def fetch_units(self, ds: Dataset, start: date, end: date) -> None:
        units = self.units(ds)
        batches = [units[i:i + UNIT_BATCH] for i in range(0, len(units), UNIT_BATCH)]
        have = self.done(ds)
        todo = [(c, k) for c in chunks(start, end, ds.max_days) for k in range(len(batches))
                if (str(c[0]), str(c[1]), k) not in have]
        print(f">> {ds.name}: {len(units)} units in {len(batches)} batches, {len(todo)} requests to make")
        for i, ((d0, d1), k) in enumerate(todo, 1):
            params = {**ds.params(d0, d1), "bmUnit": batches[k]}
            status, body, url = self.request(ds.path, params)
            n = self._store(ds, d0, d1, status, body, url, {**params, "bmUnit": f"batch {k}"},
                            tag=f"_b{k:02d}" + ("" if status == 200 else f".http{status}"), batch=k)
            if status == 200:
                if i % 20 == 0 or i == len(todo):
                    print(f"   [{i}/{len(todo)}] {d0}..{d1} batch {k}: {n} records", flush=True)
            else:
                print(f"!! [{i}/{len(todo)}] {d0}..{d1} batch {k}: HTTP {status}: {body[:200]!r}", file=sys.stderr)

    def fetch(self, ds: Dataset, start: date, end: date) -> None:
        if ds.per_unit:
            return self.fetch_units(ds, start, end)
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

def latest_version(dataset: str | None = None) -> str:
    """The newest version folder; with ``dataset``, the newest one whose manifest holds that dataset
    (a later fetch of some datasets does not hide the others)."""
    base = data_dir() / "observed" / SOURCE_ID
    versions = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.exists() else []
    if dataset:
        versions = [v for v in versions if (base / v / dataset / "manifest.jsonl").exists()]
    if not versions:
        raise FileNotFoundError(f"No ELEXON {dataset or 'data'} under {base}; run esm-fetch-elexon first")
    return versions[-1]


def load_raw(dataset: str, version: str | None = None) -> pd.DataFrame:
    """All records of a dataset as returned by the API, de-duplicated (latest publish wins)."""
    version = version or latest_version(dataset)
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
    if dataset == "B1610":
        df["time"] = settlement_start(df.settlementDate, df.settlementPeriod)
        df["nationalGridBmUnit"] = df.nationalGridBmUnitId.fillna(df.bmUnit.str.replace(r"^[TE]_", "", regex=True))
        return df.drop_duplicates(["bmUnit", "time"], keep="last").sort_values(["bmUnit", "time"]).reset_index(drop=True)
    if dataset in ("BOALF", "BOALF_WIND"):
        for c in ("timeFrom", "timeTo"):
            df[c] = pd.to_datetime(df[c], utc=True)
        return df.drop_duplicates(["nationalGridBmUnit", "acceptanceNumber", "timeFrom"], keep="last").reset_index(drop=True)
    if dataset in ("PN", "MELS", "PN_WIND"):
        df["timeFrom"] = pd.to_datetime(df["timeFrom"], utc=True)
        df["timeTo"] = pd.to_datetime(df["timeTo"], utc=True)
        key = ["nationalGridBmUnit", "timeFrom", "timeTo"] + (["notificationTime"] if dataset == "MELS" else [])
        return df.drop_duplicates(key, keep="last").sort_values(key).reset_index(drop=True)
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


def settlement_start(day: pd.Series, period: pd.Series) -> pd.Series:
    """UTC start of a settlement period: period 1 starts at local (Europe/London) midnight, periods count elapsed
    half-hours, so clock-change days have 46 or 50."""
    midnight = pd.to_datetime(day).dt.tz_localize("Europe/London").dt.tz_convert("UTC")
    return midnight + pd.to_timedelta((period.astype(int) - 1) * 30, unit="min")


def tidy_metered(version: str | None = None) -> pd.DataFrame:
    """B1610 metered generation as MW per BM unit and half-hour (MWh per period x 2), with fuel."""
    raw = load_raw("B1610", version)
    out = pd.DataFrame({"nationalGridBmUnit": raw.nationalGridBmUnit, "time": raw.time,
                        "mw": raw.quantity.astype(float) * 2.0})
    out["fuel"] = out.nationalGridBmUnit.map(bmu_fuels(version).fuel)
    return out


def bmu_fuels(version: str | None = None) -> pd.DataFrame:
    """BM unit (national grid id) -> ELEXON fuel type: the stored register, then JRC's GB thermal units.

    JRC (2018) fills units the current register no longer lists; its gas units below 40% net efficiency
    are taken as OCGT. Index: nationalGridBmUnit; columns fuel, source, elexon_id (JRC units: T_<id>).
    """
    version = version or latest_version()
    rows = {}
    ref = source_dir(version) / "REF_BMU" / "bmunits_all.json.gz"
    if ref.exists():
        with gzip.open(ref) as f:
            for u in json.load(f):
                if u.get("fuelType") and u.get("nationalGridBmUnit"):
                    rows[u["nationalGridBmUnit"]] = (u["fuelType"], "elexon_register",
                                                     u.get("elexonBmUnit") or f"T_{u['nationalGridBmUnit']}")
    jrc = data_dir() / "reference" / "jrc_ppdb" / "1.0" / "JRC-PPDB-OPEN.ver1.0.zip"
    if jrc.exists():
        import io
        import zipfile

        with zipfile.ZipFile(jrc) as z:
            u = pd.read_csv(io.BytesIO(z.read("JRC_OPEN_UNITS.csv")))
            p = pd.read_csv(io.BytesIO(z.read("JRC_OPEN_PERFORMANCE.csv")))
        j = u.merge(p, on=["eic_p", "eic_g"], how="left")
        j = j[j.country.eq("United Kingdom") & j.type_g.isin(JRC_FUEL) & ~j.name_g.astype(str).str.contains(" ")]
        for r in j.itertuples():
            fuel = JRC_FUEL[r.type_g]
            if fuel == "CCGT" and pd.notna(r.eff) and r.eff < 0.40:
                fuel = "OCGT"
            rows.setdefault(str(r.name_g), (fuel, "jrc_ppdb_2018", f"T_{r.name_g}"))
    return pd.DataFrame.from_dict(rows, orient="index", columns=["fuel", "source", "elexon_id"]).rename_axis("nationalGridBmUnit")


def _segment_mean(df: pd.DataFrame) -> pd.DataFrame:
    """Per BM unit and half-hour, the time-weighted mean MW of its linear segments."""
    hrs = (df.timeTo - df.timeFrom).dt.total_seconds() / 3600.0
    df = df.assign(mwh=(df.levelFrom.astype(float) + df.levelTo.astype(float)) / 2 * hrs, hrs=hrs,
                   time=df.timeFrom.dt.floor("30min"))
    g = df.groupby(["nationalGridBmUnit", "time"])[["mwh", "hrs"]].sum()
    return (g.mwh / g.hrs).rename("mw").reset_index()        # time-weighted mean over the covered minutes


def tidy_units(dataset: str, version: str | None = None) -> pd.DataFrame:
    """PN or MELS as MW per BM unit and half-hour (time-weighted over each half-hour's segments), with fuel."""
    raw = load_raw(dataset, version)
    if dataset == "MELS":
        # A redeclaration splits a period into segments from the old and new notifications (in force, not
        # overlapping); where two notifications give the same segment, the later one is in force.
        raw = raw.sort_values("notificationTime").drop_duplicates(["nationalGridBmUnit", "timeFrom"], keep="last")
    out = _segment_mean(raw)
    fuels = bmu_fuels(version).fuel
    out["fuel"] = out.nationalGridBmUnit.map(fuels)
    return out


def tidy_pn_by_fuel(version: str | None = None) -> pd.DataFrame:
    """Physical notifications summed by fuel: the market's own schedule, before balancing actions."""
    u = tidy_units("PN", version)
    g = u.groupby(["time", "fuel"]).mw.sum().reset_index()
    return pd.DataFrame({"time": g.time, "quantity": "generation_pn",
                         "carrier": g.fuel.map(FUEL_TO_CARRIER).fillna(g.fuel.str.lower()), "region": "GB",
                         "value": g.mw, "unit": "MW", "resolution": "PT30M", "source": f"{SOURCE_ID}/PN"})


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
