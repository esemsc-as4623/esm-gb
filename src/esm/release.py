"""Package finished runs as a citable, checkable release bundle (standard: validation/PUBLISHING.md).

    esm-release runs/<run_id> [runs/<run_id> ...] --name v0.1-cp30-stage1 \\
        --title "PyPSA-GB CP30 2030 Stage 1 reproduction" [--with-networks] [--out runs/releases]

Builds <out>/<name>/ with the layout open-TYNDP publishes on Zenodo (csvs, benchmarks, performance,
logs), plus what it leaves out: the exact merged configuration and leakage declarations of every
scenario, the code and environment pins, input data checksums, thresholds and the deviation register,
a manifest, SHA256SUMS, CITATION.cff and Zenodo metadata. Upload the folder (or its .tar.gz) to Zenodo.

Refuses runs that did not succeed, ran on uncommitted code, or ran on different esm-gb commits, unless
told otherwise: a release must be reproducible from one commit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

# outputs/<scenario>/... -> release folder, by file kind
RESULT_GLOBS = ["resources/results/*.csv", "resources/market/*.csv", "resources/analysis/*.json",
                "resources/generators/*marginal_costs*.csv"]
NETWORK_GLOBS = ["resources/network/*_solved.nc", "resources/market/*.nc"]
PERFORMANCE_GLOBS = ["resources/network/*_optimization_summary.txt", "logs/*.solver.log", "benchmarks/**/*.txt"]
# Repository files that pin code, environment, inputs and judgement; copied when present.
PINS = ["pyproject.toml", "uv.lock", "observed/catalog.yaml", "validation/comparisons.yaml",
        "validation/thresholds.yaml", "validation/deviations.yaml", "validation/periods.yaml"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True).stdout.strip()


def copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def check_runs(runs: list[Path], allow_failed: bool, allow_dirty: bool) -> list[dict]:
    metas, problems = [], []
    for r in runs:
        meta = json.loads((r / "run.json").read_text())
        metas.append(meta)
        if meta.get("status") != "success" and not allow_failed:
            problems.append(f"{r.name}: status {meta.get('status')}")
        if (meta.get("esm_gb") or {}).get("uncommitted_changes") and not allow_dirty:
            problems.append(f"{r.name}: ran with uncommitted changes")
    commits = {(m.get("esm_gb") or {}).get("commit") for m in metas}
    if len(commits) > 1 and not allow_dirty:
        problems.append(f"runs come from different esm-gb commits: {sorted(c or '?' for c in commits)}")
    if problems:
        raise SystemExit("!! not releasable:\n   " + "\n   ".join(problems)
                         + "\n   (--allow-failed / --allow-dirty to package anyway; the manifest records it)")
    return metas


def package_run(run: Path, rel: Path, with_networks: bool) -> list[str]:
    scenarios = []
    copy(run / "run.json", rel / "runs" / run.name / "run.json")
    if (run / "job.log").exists():
        copy(run / "job.log", rel / "logs" / run.name / "job.log")
    for sdir in sorted((run / "outputs").glob("*/")):
        s = sdir.name
        scenarios.append(s)
        for name, dest in [("config_resolved.yaml", rel / "config" / f"{s}.yaml"),
                           ("observed_inputs.json", rel / "validation" / s / "observed_inputs.json")]:
            if (sdir / name).exists():
                copy(sdir / name, dest)
        for globs, folder in [(RESULT_GLOBS, "csvs"), (PERFORMANCE_GLOBS, "performance"),
                              (NETWORK_GLOBS if with_networks else [], "networks")]:
            for g in globs:
                for f in sdir.glob(g):
                    copy(f, rel / folder / s / f.name)
    for sub, folder in [("benchmark", "benchmarks"), ("scores", "validation/scores"), ("ab", "benchmarks/ab"),
                        ("runtime", "performance/runtime")]:
        if (run / sub).is_dir():
            shutil.copytree(run / sub, rel / folder, dirs_exist_ok=True)
    for f in (run / "logs").rglob("*") if (run / "logs").is_dir() else []:
        if f.is_file():
            dest = rel / ("performance" if "benchmarks" in f.parts else "logs") / run.name / f.relative_to(run / "logs")
            copy(f, dest)
    return scenarios


def package_pins(rel: Path, models: set[str]) -> None:
    for p in PINS:
        if (ROOT / p).exists():
            copy(ROOT / p, rel / "inputs" / "pins" / p)
    for m in models:
        mdir = ROOT / "models" / m
        for f in [*mdir.glob("*.yaml"), *mdir.glob("*.toml"), mdir / "uv.lock", mdir / "UPSTREAM",
                  *mdir.glob("patches/*.patch"), *mdir.rglob("overlay/**/*.yaml")]:
            if f.is_file():
                copy(f, rel / "inputs" / "models" / m / f.relative_to(mdir))
    # Checksums of external data as downloaded (the data itself is not redistributed here)
    for f in [*(ROOT / "data").glob("external/*/SHA256SUMS"), *(ROOT / "data").glob("external/*/SOURCE.yaml"),
              *(ROOT / "data").glob("observed/*/*/manifest*.json")]:
        copy(f, rel / "inputs" / "data" / f.relative_to(ROOT / "data"))


def write_metadata(rel: Path, a, metas: list[dict], scenarios: list[str]) -> dict:
    model = metas[0].get("model", {})
    manifest = {
        "name": a.name, "title": a.title, "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "esm_gb": {"commit": (metas[0].get("esm_gb") or {}).get("commit"), "release_tool_commit": git("rev-parse", "HEAD"),
                   "remote": git("config", "--get", "remote.origin.url") or None},
        "model": model, "runs": [m["run_id"] for m in metas], "scenarios": scenarios,
        "flags": {"allow_failed": a.allow_failed, "allow_dirty": a.allow_dirty, "with_networks": a.with_networks},
        "licence": {"results": a.licence, "code": "see inputs/models/*/UPSTREAM and the upstream licence"},
        "reproduce": [f"git checkout {(metas[0].get('esm_gb') or {}).get('commit')}",
                      "models/<model>/setup.sh", "qsub workflows/<job>.pbs  (job named in runs/*/run.json)"],
    }
    (rel / "manifest.json").write_text(json.dumps(manifest, indent=1))
    creators = [{"name": n} for n in (a.author or [])]
    (rel / ".zenodo.json").write_text(json.dumps({
        "title": a.title, "upload_type": "dataset", "license": a.licence, "creators": creators,
        "description": a.description or a.title, "version": a.name,
        "keywords": ["energy system model", "PyPSA", "PyPSA-GB", "Great Britain", "validation", "benchmark"],
        "related_identifiers": [{"relation": "isSupplementTo", "identifier": u, "scheme": "url"}
                                for u in ([manifest["esm_gb"]["remote"]] if manifest["esm_gb"]["remote"] else [])],
    }, indent=1))
    (rel / "CITATION.cff").write_text(yaml.safe_dump({
        "cff-version": "1.2.0", "message": "If you use these results, please cite them as below.",
        "title": a.title, "version": a.name, "type": "dataset", "license": a.licence,
        "date-released": manifest["created"][:10], "authors": [{"name": n} for n in (a.author or ["TODO"])],
    }, sort_keys=False))
    return manifest


def write_readme(rel: Path, manifest: dict) -> None:
    folders = {p.name: sum(1 for f in p.rglob("*") if f.is_file()) for p in sorted(rel.iterdir()) if p.is_dir()}
    lines = [f"# {manifest['title']}", "", f"Release `{manifest['name']}`, created {manifest['created']}.", "",
             f"- esm-gb commit: `{manifest['esm_gb']['commit']}`",
             f"- model: {manifest['model'].get('name')} at `{manifest['model'].get('upstream_ref', '?')}`, "
             f"PyPSA {manifest['model'].get('pypsa_version', '?')}",
             f"- runs: {', '.join(manifest['runs'])}", f"- scenarios: {', '.join(manifest['scenarios'])}",
             f"- results licence: {manifest['licence']['results']}", "",
             "## Contents", "", "| Folder | Files | What |", "|---|---|---|"]
    what = {"benchmarks": "scorecards against references (planning studies, observations, A/B)",
            "config": "the exact merged configuration of every scenario",
            "csvs": "result tables per scenario", "inputs": "code, environment and data pins; patches; data checksums",
            "logs": "job and rule logs", "networks": "solved networks (netCDF)",
            "performance": "runtime and solver statistics per rule", "runs": "provenance of each job (run.json)",
            "validation": "leakage declarations and scores per scenario"}
    lines += [f"| `{k}/` | {n} | {what.get(k, '')} |" for k, n in folders.items()]
    lines += ["", "## Reproduce", "", *[f"    {c}" for c in manifest["reproduce"]], "",
              "## Check", "", "    sha256sum -c SHA256SUMS", ""]
    (rel / "README.md").write_text("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--name", required=True, help="release version, e.g. v0.1-cp30-stage1")
    ap.add_argument("--title", required=True)
    ap.add_argument("--description")
    ap.add_argument("--author", action="append", help="repeat per author ('Family, Given')")
    ap.add_argument("--licence", default="CC-BY-4.0", help="licence of the results (SPDX id)")
    ap.add_argument("--out", type=Path, default=ROOT / "runs" / "releases")
    ap.add_argument("--with-networks", action="store_true", help="include solved .nc files (large)")
    ap.add_argument("--allow-failed", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument("--tar", action="store_true", help="also write <name>.tar.gz")
    a = ap.parse_args(argv)

    metas = check_runs(a.runs, a.allow_failed, a.allow_dirty)
    rel = a.out / a.name
    if rel.exists():
        raise SystemExit(f"!! {rel} exists; releases are immutable, pick a new --name")
    rel.mkdir(parents=True)
    scenarios = [s for r in a.runs for s in package_run(r, rel, a.with_networks)]
    package_pins(rel, {m.get("model", {}).get("name") for m in metas} - {None})
    manifest = write_metadata(rel, a, metas, scenarios)
    write_readme(rel, manifest)
    sums = [f"{sha256(f)}  {f.relative_to(rel)}" for f in sorted(rel.rglob("*")) if f.is_file()]
    (rel / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print(f">> {len(sums)} files -> {rel}")
    if a.tar:
        with tarfile.open(f"{rel}.tar.gz", "w:gz") as t:
            t.add(rel, arcname=a.name)
        print(f">> {rel}.tar.gz")


if __name__ == "__main__":
    main()
