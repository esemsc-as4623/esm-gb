"""Score a model run against observations, with leakage checks. Model-agnostic.

    esm-score --model runs/<id>/outputs/<scenario>/resources/network/<scenario>_solved.nc \\
              --mapping models/pypsa-gb/carriers.yaml \\
              --declarations runs/<id>/outputs/<scenario>/observed_inputs.json \\
              [--declarations providers/<p>/provenance.json ...] \\
              --resolution PT1H [--period 2020-01-01/2020-02-01] --out runs/<id>/scores/<scenario>

--model takes a PyPSA netCDF (with --mapping) or a tidy parquet (any model). Declarations are
required: a run without them cannot be told apart from one that was fed its targets. Pass
--no-declarations to score anyway; every comparison is then marked 'undeclared', not 'clean'.

Each comparison gets a status:
    clean       no declared input overlaps its targets in the scoring period -> counts as skill
    leaked      a declared input overlaps -> shown, never counted as skill
    suspect     clean, but agreement is too good to be a prediction (r >= .995, NRMSE <= 3%,
                energy within 1%): probably an undeclared input; fix the declarations
    undeclared  scored without declarations
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from esm.observed import elexon
from esm.validation import leakage, metrics, tidy

ROOT = Path(__file__).resolve().parents[3]

OBSERVED = {
    "elexon:FUELHH": lambda v: elexon.tidy_generation("FUELHH", v),
    "elexon:FUELINST": lambda v: elexon.tidy_generation("FUELINST", v),
    "elexon:AGWS": lambda v: elexon.tidy_wind_solar(v),
    "elexon:MID": lambda v: elexon.tidy_price(v),
    "elexon:DEMAND": lambda v: elexon.tidy_demand(v),
}


def load_model(path: Path, mapping: Path | None) -> pd.DataFrame:
    if path.suffix == ".nc":
        if mapping is None:
            raise SystemExit("--mapping is required for a PyPSA netCDF")
        from esm.adapters import pypsa_nc
        return tidy.check(pypsa_nc.read(path, mapping, source=str(path)))
    return tidy.check(pd.read_parquet(path))


def _clean(x):
    if isinstance(x, float) and not np.isfinite(x):
        return None
    if isinstance(x, (np.floating, np.integer)):
        return _clean(x.item())
    return x


def score(model: pd.DataFrame, comparisons: list[dict], declarations: list[leakage.Declaration] | None,
          resolution: str, start: pd.Timestamp, end: pd.Timestamp, elexon_version: str | None) -> list[dict]:
    cache: dict[str, pd.DataFrame] = {}
    rows = []
    for c in comparisons:
        src = c["observed"]["source"]
        region = None if c.get("region") == "*" else c.get("region", "GB")
        row = {"id": c["id"], "kind": c.get("kind", "series"), "observed_source": src,
               "model_keys": c["model"], "observed_keys": c["observed"]["keys"],
               "caveat": c.get("caveat", "")}
        try:
            if src not in cache:
                cache[src] = tidy.check(OBSERVED[src](elexon_version))
            obs = tidy.series(cache[src], c["observed"]["keys"], region, resolution)
            mod = tidy.series(model, c["model"], region, resolution)
            if c.get("model_minus"):
                mod = mod - tidy.series(model, c["model_minus"], region, resolution)
        except (KeyError, FileNotFoundError, ValueError) as e:
            rows.append({**row, "status": "error", "error": str(e)})
            continue
        obs, mod = obs[(obs.index >= start) & (obs.index < end)], mod[(mod.index >= start) & (mod.index < end)]
        fn = metrics.price_metrics if row["kind"] == "price" else metrics.series_metrics
        m = fn(mod, obs)
        m.update({f"skill_vs_naive_{k}": v for k, v in
                  metrics.skill(mod, obs, metrics.seasonal_naive(obs)).items() if k != "n"})
        targets = sorted(set(c["model"]) | set(c.get("model_minus", [])) | set(c["observed"]["keys"]))
        if declarations is None:
            status, hits = "undeclared", []
        else:
            v = leakage.check(targets, start, end, declarations)
            status, hits = v.status, v.hits
            if status == "clean" and leakage.suspicious(m):
                status = "suspect"
        rows.append({**row, "status": status, "leaks": hits, "metrics": {k: _clean(x) for k, x in m.items()}})
    return rows


def scorecard(rows: list[dict], meta: dict) -> str:
    lines = [f"# Scorecard: {meta['model']}", "",
             f"Period {meta['start']} to {meta['end']} at {meta['resolution']}; "
             f"declarations: {meta['declarations'] or 'NONE'}", "",
             "| id | status | energy ratio | r | NRMSE | std ratio | duration W1 | skill vs naive (MAE) |",
             "|---|---|---|---|---|---|---|---|"]
    f = lambda x, d=2: "" if x is None else f"{x:.{d}f}"
    for r in rows:
        if r["status"] == "error":
            lines.append(f"| {r['id']} | error | {r['error'][:60]} |||||| ")
            continue
        m = r["metrics"]
        lines.append(f"| {r['id']} | **{r['status']}** | {f(m.get('energy_ratio'))} | {f(m.get('r'), 3)} | "
                     f"{f(m.get('nrmse'))} | {f(m.get('std_ratio'))} | {f(m.get('duration_w1'))} | "
                     f"{f(m.get('skill_vs_naive_skill_mae'))} |")
    leaks = [r for r in rows if r.get("leaks")]
    if leaks:
        lines += ["", "## Leaked: not skill", ""]
        for r in leaks:
            for h in r["leaks"]:
                lines.append(f"- **{r['id']}** <- `{h['key']}` ({h['how']}, {h['source']}): {h['why']}")
    sus = [r["id"] for r in rows if r["status"] == "suspect"]
    if sus:
        lines += ["", f"**Suspect** (near-perfect but undeclared; check the declarations): {', '.join(sus)}"]
    cav = [r for r in rows if r.get("caveat")]
    if cav:
        lines += ["", "## Caveats", ""] + [f"- {r['id']}: {r['caveat']}" for r in cav]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--mapping", type=Path)
    ap.add_argument("--declarations", type=Path, action="append", default=[])
    ap.add_argument("--no-declarations", action="store_true")
    ap.add_argument("--comparisons", type=Path, default=ROOT / "validation" / "comparisons.yaml")
    ap.add_argument("--resolution", default="PT1H")
    ap.add_argument("--period", help="START/END (UTC, END exclusive); default: the model's time range")
    ap.add_argument("--elexon-version", help="data/observed/elexon_bmrs/<version> (default: latest)")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)

    if not a.declarations and not a.no_declarations:
        ap.error("give --declarations (observed inputs of the run), or --no-declarations")
    decl = None if a.no_declarations else leakage.load(a.declarations)
    model = load_model(a.model, a.mapping)
    if a.period:
        s, e = a.period.split("/")
        start, end = pd.Timestamp(s, tz="UTC"), pd.Timestamp(e, tz="UTC")
    else:
        start = model["time"].min()
        end = model["time"].max() + pd.Timedelta(model["resolution"].iloc[0])
    comps = yaml.safe_load(a.comparisons.read_text())["comparisons"]
    rows = score(model, comps, decl, a.resolution, start, end, a.elexon_version)
    meta = {"model": str(a.model), "start": str(start), "end": str(end), "resolution": a.resolution,
            "declarations": [str(p) for p in a.declarations], "comparisons": str(a.comparisons),
            "elexon_version": a.elexon_version or elexon.latest_version(),
            "written": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "scores.json").write_text(json.dumps({"meta": meta, "comparisons": rows}, indent=1, default=str))
    (a.out / "scorecard.md").write_text(scorecard(rows, meta))
    print((a.out / "scorecard.md").read_text())


if __name__ == "__main__":
    main()
