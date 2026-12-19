"""Leakage guards: a metric is only reported as skill if its target was not given to the model.

A run carries DECLARATIONS of every observed quantity that went into it, from two places:
  * the model (models/<model>/observed_inputs.yaml, evaluated against the run's resolved config);
  * input providers outside the model (ML models etc.), via their provenance.json.

Each declaration:
    key        "quantity/carrier" pattern, fnmatch-style ("generation/*" matches every carrier)
    start,end  UTC period of the observed data used ([start, end))
    how        direct  - the observed series is fed in (e.g. nuclear availability = ESPENI output)
               fitted  - a parameter was fitted to it (e.g. daily MC from MID prices)
               tuned   - a constant was hand-tuned by looking at it (e.g. coal +£15/MWh)
    source     dataset (e.g. "espeni:ELEC_POWER_ELEX_NUCLEAR")
    why        one line, with a code reference

check() marks a scored comparison 'leaked' when any of its target keys matches a declaration whose
period overlaps the scoring period. A leaked comparison is still computed and shown, but never
counted as skill. suspicious() is the second line of defence: near-perfect agreement on something
nobody declared usually means an undeclared input.
"""
from __future__ import annotations

import fnmatch
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

HOW = ("direct", "fitted", "tuned")


@dataclass(frozen=True)
class Declaration:
    key: str
    start: pd.Timestamp
    end: pd.Timestamp
    how: str
    source: str = ""
    why: str = ""
    origin: str = ""   # which file / provider declared it

    def __post_init__(self):
        if self.how not in HOW:
            raise ValueError(f"how must be one of {HOW}, got {self.how!r}")
        if not self.end > self.start:
            raise ValueError(f"empty period for {self.key}: {self.start}..{self.end}")

    def covers(self, key: str, start: pd.Timestamp, end: pd.Timestamp) -> bool:
        return fnmatch.fnmatchcase(key, self.key) and self.start < end and start < self.end

    def to_json(self) -> dict:
        d = asdict(self)
        d["start"], d["end"] = str(self.start), str(self.end)
        return d


@dataclass
class Verdict:
    status: str                         # clean | leaked
    hits: list[dict] = field(default_factory=list)


def _ts(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def load(paths: list[str | Path]) -> list[Declaration]:
    """Read declaration files (JSON: {"declarations": [...]}, or a provider provenance.json)."""
    out = []
    for p in paths:
        doc = json.loads(Path(p).read_text())
        items = doc.get("declarations")
        if items is None and "trained_on" in doc:            # provider provenance.json
            items = [{**d, "how": d.get("how", "fitted")} for d in doc["trained_on"]]
        if items is None:
            raise ValueError(f"{p}: no 'declarations' or 'trained_on' list")
        for d in items:
            out.append(Declaration(key=d["key"], start=_ts(d["start"]), end=_ts(d["end"]),
                                   how=d["how"], source=d.get("source", ""), why=d.get("why", ""),
                                   origin=d.get("origin", str(p))))
    return out


def check(target_keys: list[str], start, end, declarations: list[Declaration]) -> Verdict:
    start, end = _ts(start), _ts(end)
    hits = []
    for k in target_keys:
        for d in declarations:
            if d.covers(k, start, end):
                hits.append({"target": k, **d.to_json()})
    return Verdict("leaked" if hits else "clean", hits)


def suspicious(m: dict, r_min: float = 0.995, nrmse_max: float = 0.03, ratio_tol: float = 0.01) -> bool:
    """Agreement too good to be a prediction: probable undeclared input."""
    r, nrmse, ratio = m.get("r"), m.get("nrmse"), m.get("energy_ratio")
    return (r is not None and nrmse is not None and ratio is not None
            and r >= r_min and nrmse <= nrmse_max and abs(ratio - 1) <= ratio_tol)
