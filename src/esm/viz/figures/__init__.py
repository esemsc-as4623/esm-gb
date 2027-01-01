"""Validation figures, one module per stage: overview, stage1 (day-ahead market), stage2 (balancing mechanism).

    uv run esm-figures [--only stages hourly scatter swings largest assets nonbmu] [--out runs/analysis_egu]

File names follow <stage>_fig<N>_<desc>. Figures are PNG at 300 dpi; a copy of the current set is kept in figures/.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from esm.viz.figures.common import ROOT

FIGURES = ("stages", "hourly", "scatter", "swings", "largest", "assets", "nonbmu")


def render(todo, out: Path) -> None:
    from esm.viz.figures import overview, stage1, stage2
    run = {"stages": overview.fig_stages, "hourly": stage1.fig_hourly, "scatter": stage1.fig_scatter,
           "swings": stage1.fig_swings, "largest": stage1.fig_largest_bmu, "assets": stage2.fig_assets,
           "nonbmu": stage2.fig_nonbmu}
    for k in todo:
        run[k](out)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "runs/analysis_egu")
    ap.add_argument("--only", nargs="*", choices=FIGURES)
    a = ap.parse_args(argv)
    render(a.only or FIGURES, a.out)


if __name__ == "__main__":
    main()
