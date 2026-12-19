"""Write the leakage declarations of one PyPSA-GB scenario (observed_inputs.yaml -> JSON).

Runs in the model's environment from build/PyPSA-GB, because it resolves the scenario with
upstream's own config loader (defaults + config + scenarios + our study), i.e. exactly the config
the run used. Called by model.sh after each scenario; output goes beside the scenario's outputs.

    python models/pypsa-gb/declare_inputs.py SCENARIO OUT.json
"""
from __future__ import annotations

import fnmatch
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

MODEL_DIR = Path(__file__).resolve().parent


def get(cfg: dict, dotted: str):
    """The value at a dotted config path. A missing path is an error, not None: when upstream renames
    a key, a rule that silently stopped matching would report leaked metrics as skill."""
    cur = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise KeyError(f"observed_inputs.yaml: config path {dotted!r} does not exist in the resolved "
                           f"scenario (renamed upstream?); fix the rule")
        cur = cur[part]
    return cur


def holds(when: dict, cfg: dict, scenario: str) -> bool:
    for k, want in (when or {}).items():
        if k == "historical":
            if (int(cfg.get("modelled_year") or 9999) <= 2024) != bool(want):
                return False
        elif k == "scenario_glob":
            if not fnmatch.fnmatchcase(scenario, want):
                return False
        elif get(cfg, k) != want:
            return False
    return True


def solve_period(cfg: dict) -> tuple[pd.Timestamp, pd.Timestamp]:
    sp = cfg.get("solve_period") or {}
    year = int(cfg["modelled_year"])
    if sp.get("enabled") and sp.get("start") and sp.get("end"):
        start = pd.Timestamp(sp["start"], tz="UTC")
        end = pd.Timestamp(sp["end"], tz="UTC") + pd.Timedelta(minutes=int(cfg.get("timestep_minutes", 60)))
        return start, end
    return pd.Timestamp(f"{year}-01-01", tz="UTC"), pd.Timestamp(f"{year + 1}-01-01", tz="UTC")


def period(spec: str, cfg: dict) -> tuple[pd.Timestamp, pd.Timestamp]:
    if spec.startswith("year:"):
        y = int(cfg[spec.split(":", 1)[1]])
        return pd.Timestamp(f"{y}-01-01", tz="UTC"), pd.Timestamp(f"{y + 1}-01-01", tz="UTC")
    if spec.startswith("fixed:"):
        a, b = spec.split(":", 1)[1].split("/")
        return pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
    if spec.startswith("solve"):
        start, end = solve_period(cfg)
        pad = spec[len("solve"):]
        if pad:
            days = pd.Timedelta(days=int(pad.lstrip("+-").rstrip("d")))
            start, end = start - days, end + days
        return start, end
    raise ValueError(f"unknown period spec {spec!r}")


def declare(scenario: str, cfg: dict, rules: list[dict]) -> list[dict]:
    out = []
    for r in rules:
        if holds(r.get("when"), cfg, scenario):
            start, end = period(r["period"], cfg)
            out.append({"key": r["key"], "start": str(start), "end": str(end), "how": r["how"],
                        "source": r.get("source", ""), "why": r.get("why", ""),
                        "origin": "models/pypsa-gb/observed_inputs.yaml"})
    return out


def main() -> None:
    scenario, out = sys.argv[1], Path(sys.argv[2])
    sys.path.insert(0, str(Path.cwd()))
    from config.config_loader import get_scenario  # upstream, resolved like the run

    cfg = get_scenario(scenario)
    rules = yaml.safe_load((MODEL_DIR / "observed_inputs.yaml").read_text())["rules"]
    doc = {"scenario": scenario, "model": "pypsa-gb",
           "written": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "solve_period": [str(t) for t in solve_period(cfg)],
           "declarations": declare(scenario, cfg, rules)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1))
    print(f"   {len(doc['declarations'])} observed-input declarations -> {out}")
    # The exact merged configuration of the run, for publishing (esm-release) and for re-running.
    resolved = out.parent / "config_resolved.yaml"
    resolved.write_text(f"# {scenario}: merged by upstream's config_loader.get_scenario\n"
                        + yaml.safe_dump(json.loads(json.dumps(cfg, default=str)), sort_keys=False))
    print(f"   resolved configuration -> {resolved}")


if __name__ == "__main__":
    main()
