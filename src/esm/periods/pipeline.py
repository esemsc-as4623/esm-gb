"""[signal] x [method] -> out-of-distribution periods -> candidate windows -> train/test splits.

    esm-periods --config validation/periods.yaml --out data/derived/periods/<tag>

Reproducible: everything is set in the config; the output manifest records the config (and its
sha256), the ELEXON data version and the sha256 of every raw file's manifest, the git commit and
package versions. Outputs (in --out):

    flags.parquet     time, signal, method, score, flag            (every hour, every run)
    events.csv        signal, method, start, end, hours, peak_score, direction
    windows.csv       candidate windows ranked by OOD score, per category
    splits.yaml       per year: test windows (most out-of-distribution, per category) and train
                      windows (least, spread over the year, never within buffer_days of a test window)
    manifest.json

The splits are a SELECTION of periods from observed outcomes, the same as choosing a test set by
stratification; no observed values enter any model through them. Models and input providers then
declare their training windows (esm.validation.leakage), so a test window that overlaps training
data is flagged when scored.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from esm.observed import elexon
from esm.periods import detectors
from esm.periods.signals import Signals

ROOT = Path(__file__).resolve().parents[3]


def run_detectors(cfg: dict, sig: Signals, start, end) -> pd.DataFrame:
    rows = []
    for r in cfg["runs"]:
        name = r["signal"]
        try:
            s = sig.get(name)
        except FileNotFoundError as e:
            print(f"!! {name}: {e}", file=sys.stderr)
            continue
        s = s[(s.index >= start) & (s.index < end)]
        for method, params in r["methods"].items():
            params = {**({"side": r["side"]} if "side" in r and method != "vmbt" else {}), **(params or {})}
            print(f">> {name} x {method} {params}")
            fn = detectors.METHODS[method]
            if cfg.get("per_year", True):     # each year on its own: regime shifts are not anomalies
                out = pd.concat([fn(g, **params) for _, g in s.groupby(s.index.year) if g.notna().sum() > 24 * 30])
            else:
                out = fn(s, **params)
            rows.append(out.assign(signal=name, method=method).rename_axis("time").reset_index())
    return pd.concat(rows, ignore_index=True)


def _runs(flag: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """Runs of True as [start, end) positions, merging runs separated by <= gap False values."""
    idx = np.flatnonzero(flag)
    if not len(idx):
        return []
    breaks = np.flatnonzero(np.diff(idx) > gap + 1)
    starts = np.concatenate(([idx[0]], idx[breaks + 1]))
    ends = np.concatenate((idx[breaks], [idx[-1]])) + 1
    return list(zip(starts.tolist(), ends.tolist()))


def to_events(flags: pd.DataFrame, gap_hours: int, min_hours: int) -> pd.DataFrame:
    out = []
    for (signal, method), g in flags.groupby(["signal", "method"]):
        g = g.set_index("time").sort_index()
        f = g["flag"]
        if not f.any():
            continue
        runs = _runs(f.to_numpy(), gap_hours)
        for i, j in runs:                                   # [i, j) positions
            if j - i < min_hours:
                continue
            seg = g.iloc[i:j]
            peak = seg["score"].iloc[int(np.nanargmax(seg["score"].abs().to_numpy()))]
            out.append({"signal": signal, "method": method, "start": seg.index[0], "end": seg.index[-1],
                        "hours": j - i, "peak_score": float(peak),
                        "direction": "high" if peak > 0 else "low"})
    return pd.DataFrame(out)


def windows(flags: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Score every candidate window: per category, the mean share of (signal, method) runs that flag
    each hour, averaged over the window."""
    length, step = pd.Timedelta(days=cfg["length_days"]), pd.Timedelta(days=cfg["step_days"])
    rows = []
    for cat, signals in cfg["categories"].items():
        sub = flags[flags["signal"].isin(signals)]
        if sub.empty:
            continue
        share = sub.pivot_table(index="time", columns=["signal", "method"], values="flag",
                                aggfunc="first").astype(float).mean(axis=1)
        roll = share.rolling(length, min_periods=int(length / pd.Timedelta("1h") * 0.9)).mean()
        starts = pd.date_range(share.index.min().ceil("D"), share.index.max() - length, freq=step)
        ends = starts + length - pd.Timedelta("1h")
        sc = roll.reindex(ends).values
        rows.append(pd.DataFrame({"category": cat, "start": starts, "end": starts + length, "ood_score": sc}))
    w = pd.concat(rows, ignore_index=True).dropna()
    w["all_score"] = w.groupby("start")["ood_score"].transform("mean")
    return w


def _non_overlapping_top(w: pd.DataFrame, k: int, by: str, taken: list, buffer: pd.Timedelta,
                         ascending: bool = False) -> list:
    picked = []
    for _, r in w.sort_values(by, ascending=ascending).iterrows():
        if any(r["start"] < e + buffer and s - buffer < r["end"] for s, e in taken + picked):
            continue
        picked.append((r["start"], r["end"]))
        if len(picked) == k:
            break
    return picked


def splits(w: pd.DataFrame, cfg: dict) -> dict:
    buffer = pd.Timedelta(days=cfg["buffer_days"])
    out = {}
    for year in cfg["years"]:
        wy = w[w["start"].dt.year == year]
        if wy.empty:
            continue
        test, labels = [], []
        for cat in wy["category"].unique():
            got = _non_overlapping_top(wy[wy["category"] == cat], cfg["test_per_category"], "ood_score",
                                       test, buffer)
            test += got
            labels += [cat] * len(got)
        # train: least out-of-distribution windows overall, at most one per month for spread
        allw = wy.drop_duplicates("start")
        train = []
        for month in range(1, 13):
            cand = allw[allw["start"].dt.month == month]
            train += _non_overlapping_top(cand, 1, "all_score", test + train, buffer, ascending=True)
        train = sorted(train)
        if len(train) > cfg["train_windows"]:            # keep an even spread over the year
            keep = np.unique(np.linspace(0, len(train) - 1, cfg["train_windows"]).round().astype(int))
            train = [train[i] for i in keep]
        out[str(year)] = {
            "test": [{"category": c, "start": str(s), "end": str(e)} for c, (s, e) in zip(labels, test)],
            "train": [{"start": str(s), "end": str(e)} for s, e in train],
            "buffer_days": cfg["buffer_days"],
        }
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(cfg_path: Path, cfg: dict, version: str) -> dict:
    src = elexon.source_dir(version)
    try:
        commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True,
                                    text=True).stdout.strip())
    except Exception:
        commit, dirty = None, None
    pkgs = {p: metadata.version(p) for p in ("numpy", "pandas", "statsmodels", "prophet")
            if _installed(p)}
    return {"config": str(cfg_path), "config_sha256": _sha(cfg_path), "config_resolved": cfg,
            "elexon_version": version,
            "elexon_manifests": {p.parent.name: _sha(p) for p in sorted(src.glob("*/manifest.jsonl"))},
            "git_commit": commit, "git_dirty": dirty, "packages": pkgs,
            "written": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _installed(p: str) -> bool:
    try:
        metadata.version(p)
        return True
    except metadata.PackageNotFoundError:
        return False


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=ROOT / "validation" / "periods.yaml")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only-signal", action="append", help="restrict to these signals (quick runs)")
    ap.add_argument("--skip-method", action="append", default=[], help="e.g. prophet for quick runs")
    a = ap.parse_args(argv)

    cfg = yaml.safe_load(a.config.read_text())
    version = cfg.get("elexon_version") or elexon.latest_version()
    if a.only_signal:
        cfg["runs"] = [r for r in cfg["runs"] if r["signal"] in a.only_signal]
    for r in cfg["runs"]:
        r["methods"] = {m: p for m, p in r["methods"].items() if m not in a.skip_method}
    start = pd.Timestamp(cfg["period"]["start"], tz="UTC")
    end = pd.Timestamp(cfg["period"]["end"], tz="UTC")

    np.random.seed(cfg.get("seed", 0))
    flags = run_detectors(cfg, Signals(version), start, end)
    a.out.mkdir(parents=True, exist_ok=True)
    flags.to_parquet(a.out / "flags.parquet")
    ev = to_events(flags, cfg["events"]["merge_gap_hours"], cfg["events"]["min_hours"])
    ev.to_csv(a.out / "events.csv", index=False)
    w = windows(flags, cfg["windows"])
    w.sort_values(["category", "ood_score"], ascending=[True, False]).to_csv(a.out / "windows.csv", index=False)
    sp = splits(w, cfg["splits"])
    (a.out / "splits.yaml").write_text(yaml.safe_dump(sp, sort_keys=False))
    (a.out / "manifest.json").write_text(json.dumps(manifest(a.config, cfg, version), indent=1, default=str))
    print(f">> {len(ev)} events; splits for {list(sp)} -> {a.out}")
    for y, s in sp.items():
        print(f"   {y}: test " + ", ".join(f"{t['category']} {t['start'][:10]}" for t in s["test"]))
        print(f"   {y}: train " + ", ".join(t["start"][:10] for t in s["train"]))


if __name__ == "__main__":
    main()
