"""Metrics for judging expansion plans when the real world is not the target (validation/PLAN.md §2d).

A capacity-expansion plan is judged by how it behaves under conditions it was not optimised for, and
compared with other plans on the same conditions, not by how closely it reproduces history. These
functions work on model outputs (any model, via the tidy tables) over an ensemble of conditions:
weather years, demand peaks, outages, price shocks, replayed historical stress events.

    stress_events      runs of hours beyond a fixed physical threshold -> events (duration, depth, peak)
    event_summary      frequency per year, duration and severity statistics of those events
    exceedance         empirical exceedance curve P(X > x), e.g. of event severity or annual cost
    var_cvar           value-at-risk and conditional value-at-risk (expected shortfall) of a loss
    adequacy           LOLE (h/yr), EENS (MWh/yr), loss-of-load events, from unserved energy
    peak_hours         the hours at or above a demand quantile (P90, P95), to score plans on them
    regret             regret of each plan in each condition against the best plan in hindsight
    generalisation_gap metric on held-out conditions minus metric on the conditions planned for

Thresholds are fixed physical quantities (MW of margin, a boundary limit, VOLL), never quantiles of the
model's own output, so plans are compared on the same yardstick.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def stress_events(x: pd.Series, threshold: float, below: bool = True, min_hours: int = 1,
                  merge_gap_hours: int = 0) -> pd.DataFrame:
    """Runs where ``x`` is below (or above) ``threshold``: start, end, hours, depth, peak.

    depth is the integrated exceedance (e.g. MWh of margin shortfall: sum of threshold - x over the run,
    times the step in hours); peak is the worst single value. Gaps of up to merge_gap_hours are bridged.
    """
    x = x.dropna().sort_index()
    if x.empty:
        return pd.DataFrame(columns=["start", "end", "hours", "depth", "peak"])
    step_h = (x.index[1] - x.index[0]) / pd.Timedelta("1h") if len(x) > 1 else 1.0
    gap = (threshold - x) if below else (x - threshold)
    flag = (gap > 0).to_numpy()
    idx = np.flatnonzero(flag)
    if not len(idx):
        return pd.DataFrame(columns=["start", "end", "hours", "depth", "peak"])
    breaks = np.flatnonzero(np.diff(idx) > merge_gap_hours / step_h + 1)
    starts = np.concatenate(([idx[0]], idx[breaks + 1]))
    ends = np.concatenate((idx[breaks], [idx[-1]])) + 1
    rows = []
    for i, j in zip(starts, ends):
        seg, g = x.iloc[i:j], gap.iloc[i:j].clip(lower=0)
        hours = (j - i) * step_h
        if hours < min_hours:
            continue
        rows.append({"start": seg.index[0], "end": seg.index[-1], "hours": hours,
                     "depth": float(g.sum() * step_h), "peak": float(seg.min() if below else seg.max())})
    return pd.DataFrame(rows)


def event_summary(events: pd.DataFrame, years: float) -> dict:
    """Frequency (events per year), duration and severity statistics of stress events."""
    if events.empty:
        return {"events_per_year": 0.0, "hours_per_year": 0.0, "mean_hours": 0.0, "max_hours": 0.0,
                "depth_per_year": 0.0, "max_depth": 0.0}
    return {"events_per_year": len(events) / years, "hours_per_year": float(events["hours"].sum()) / years,
            "mean_hours": float(events["hours"].mean()), "max_hours": float(events["hours"].max()),
            "depth_per_year": float(events["depth"].sum()) / years, "max_depth": float(events["depth"].max())}


def exceedance(values: pd.Series | np.ndarray) -> pd.DataFrame:
    """Empirical exceedance curve: value and P(X > value) (Weibull plotting position)."""
    v = np.sort(np.asarray(values, dtype=float)[~np.isnan(np.asarray(values, dtype=float))])[::-1]
    n = len(v)
    return pd.DataFrame({"value": v, "p_exceed": np.arange(1, n + 1) / (n + 1)})


def var_cvar(loss: pd.Series | np.ndarray, alpha: float = 0.95) -> dict:
    """VaR_alpha (the alpha-quantile of the loss) and CVaR_alpha (mean of losses at or above it).

    loss is "higher is worse": annual system cost, unserved energy, curtailment, constraint cost across
    ensemble members. With few members (e.g. 15 weather years) CVaR_0.9 is the mean of the worst one or two.
    """
    v = np.asarray(loss, dtype=float)
    v = v[~np.isnan(v)]
    var = float(np.quantile(v, alpha))
    return {"mean": float(v.mean()), f"VaR_{alpha}": var, f"CVaR_{alpha}": float(v[v >= var].mean()),
            "worst": float(v.max()), "n": int(len(v))}


def adequacy(unserved_mw: pd.Series, years: float) -> dict:
    """LOLE (hours per year with any unserved energy), EENS (MWh per year), loss-of-load events per year.

    The GB reliability standard is LOLE 3 h/yr.
    """
    u = unserved_mw.fillna(0.0)
    step_h = (u.index[1] - u.index[0]) / pd.Timedelta("1h") if len(u) > 1 else 1.0
    ev = stress_events(u, 0.0, below=False)
    return {"LOLE_h_per_year": float((u > 0).sum() * step_h) / years,
            "EENS_MWh_per_year": float(u.sum() * step_h) / years,
            "LOL_events_per_year": len(ev) / years}


def peak_hours(demand: pd.Series, q: float = 0.95) -> pd.DatetimeIndex:
    """Hours with demand at or above its q-quantile: the P90/P95 peaks a plan should withstand."""
    return demand.index[demand >= demand.quantile(q)]


def regret(cost: pd.DataFrame) -> pd.DataFrame:
    """Regret table from cost[condition, plan]: cost minus the cheapest plan in that condition.

    Returns per plan the mean, max (minimax-regret criterion) and the share of conditions in which it is
    the best plan. Lower is better. ``cost`` may be any loss (system cost, EENS, a weighted score).
    """
    r = cost.sub(cost.min(axis=1), axis=0)
    return pd.DataFrame({"mean_regret": r.mean(), "max_regret": r.max(),
                         "best_share": (r == 0).mean()}).sort_values("max_regret")


def generalisation_gap(metric_planned: float, metric_heldout: float) -> dict:
    """Held-out minus planned-for value of a loss metric, absolute and relative.

    A plan optimised on some weather years and judged on others: a large gap means the plan is fitted to
    the conditions it was planned on (the analogue of backtest overfitting in finance).
    """
    return {"planned": metric_planned, "heldout": metric_heldout, "gap": metric_heldout - metric_planned,
            "rel_gap": (metric_heldout - metric_planned) / abs(metric_planned) if metric_planned else np.nan}
