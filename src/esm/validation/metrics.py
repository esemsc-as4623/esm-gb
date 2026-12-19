"""Metrics comparing a modelled series with an observed one. Pure functions of two pd.Series.

Both series must share index and resolution (use tidy.series(..., resolution=...)); periods where
either is NaN are dropped and counted in 'n_dropped'. Values in MW (or GBP/MWh for prices).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _align(model: pd.Series, obs: pd.Series) -> tuple[pd.Series, pd.Series, int]:
    idx = model.index.intersection(obs.index)
    m, o = model.reindex(idx), obs.reindex(idx)
    ok = m.notna() & o.notna()
    return m[ok], o[ok], int((~ok).sum())


def _hours(s: pd.Series) -> float:
    step = pd.Series(s.index).diff().median()
    return step / pd.Timedelta("1h") if pd.notna(step) else 1.0


def wasserstein1(a: np.ndarray, b: np.ndarray, n: int = 1001) -> float:
    """W1 distance between two empirical distributions (= mean gap between duration curves)."""
    q = np.linspace(0, 1, n)
    return float(np.mean(np.abs(np.quantile(a, q) - np.quantile(b, q))))


def series_metrics(model: pd.Series, obs: pd.Series) -> dict:
    m, o, dropped = _align(model, obs)
    if len(o) < 2:
        return {"n": len(o), "n_dropped": dropped}
    err = m - o
    scale = float(np.mean(np.abs(o))) or np.nan
    h = _hours(o)
    out = {
        "n": len(o), "n_dropped": dropped,
        "obs_mean": float(o.mean()), "model_mean": float(m.mean()),
        "obs_energy": float(o.sum() * h), "model_energy": float(m.sum() * h),   # MWh if MW
        "energy_ratio": float(m.sum() / o.sum()) if o.sum() != 0 else np.nan,
        "bias": float(err.mean()),
        "mae": float(np.abs(err).mean()),
        "rmse": float(np.sqrt((err ** 2).mean())),
        "nrmse": float(np.sqrt((err ** 2).mean()) / scale),
        "nmae": float(np.abs(err).mean() / scale),
        "r": float(np.corrcoef(m, o)[0, 1]) if m.std() > 0 and o.std() > 0 else np.nan,
        "std_ratio": float(m.std() / o.std()) if o.std() > 0 else np.nan,
        "duration_w1": wasserstein1(m.values, o.values) / scale,
    }
    if len(o) > 2:
        dm, do = np.diff(m.values), np.diff(o.values)
        out["ramp_w1"] = wasserstein1(dm, do) / scale
        out["ramp_std_ratio"] = float(np.std(dm) / np.std(do)) if np.std(do) > 0 else np.nan
    return out


def price_metrics(model: pd.Series, obs: pd.Series) -> dict:
    out = series_metrics(model, obs)
    m, o, _ = _align(model, obs)
    if len(o) < 2:
        return out
    for name, s in (("model", m), ("obs", o)):
        out[f"{name}_p05"] = float(s.quantile(0.05))
        out[f"{name}_p95"] = float(s.quantile(0.95))
        out[f"{name}_max"] = float(s.max())
        out[f"{name}_negative_periods"] = int((s < 0).sum())
    dm, do = m.resample("D").agg(["min", "max", "mean", "count"]), o.resample("D").agg(["min", "max", "mean", "count"])
    full = (dm["count"] == dm["count"].max()) & (do["count"] == do["count"].max())
    sm, so = (dm["max"] - dm["min"])[full], (do["max"] - do["min"])[full]
    if len(so) > 2 and sm.std() > 0 and so.std() > 0:
        out["daily_spread_r"] = float(np.corrcoef(sm, so)[0, 1])
        out["daily_spread_ratio"] = float(sm.mean() / so.mean())
    dmean, omean = dm["mean"][full], do["mean"][full]
    denom = (np.abs(dmean) + np.abs(omean)) / 2
    ok = denom > 0
    out["daily_smape"] = float(np.mean(np.abs(dmean - omean)[ok] / denom[ok]))
    return out


def seasonal_naive(obs: pd.Series, lag: str = "7D") -> pd.Series:
    """Benchmark forecast: the observed value one week earlier (Lago et al. 2021)."""
    return obs.shift(freq=pd.Timedelta(lag)).reindex(obs.index)


def skill(model: pd.Series, obs: pd.Series, baseline: pd.Series) -> dict:
    """1 - error(model)/error(baseline) on the periods where all three exist."""
    idx = model.dropna().index.intersection(obs.dropna().index).intersection(baseline.dropna().index)
    m, o, b = model[idx], obs[idx], baseline[idx]
    mae_m, mae_b = float(np.abs(m - o).mean()), float(np.abs(b - o).mean())
    mse_m, mse_b = float(((m - o) ** 2).mean()), float(((b - o) ** 2).mean())
    return {"n": len(idx), "rmae": mae_m / mae_b if mae_b else np.nan,
            "skill_mae": 1 - mae_m / mae_b if mae_b else np.nan,
            "skill_mse": 1 - mse_m / mse_b if mse_b else np.nan}


# -- benchmark accuracy suite (Wen, Jaxa-Rozen & Trutnevyte 2022, Appl. Energy 325:119906, Table 1) --------
# The suite open-TYNDP reports per benchmark table (scripts/sb/make_benchmark.py), for comparing a model
# with a reference study across indicators (capacity, energy, flows by carrier and zone), not for hourly
# series. Same conventions as open-TYNDP so numbers are comparable: eps in the denominators, pairs with a
# missing side dropped and counted, no composite score.

BENCH_EPS = 1e-6


def benchmark_metrics(model: pd.Series, ref: pd.Series) -> dict:
    """sMPE (signed bias), sMAPE, sMdAPE (shares, bounded by 2), RMSLE, over pairs indexed alike."""
    m, r = model.align(ref, join="outer")
    missing = int((m.isna() | r.isna()).sum())
    ok = m.notna() & r.notna()
    m, r = m[ok].astype(float), r[ok].astype(float)
    den = (m.abs() + r.abs()) / 2 + BENCH_EPS
    ratio = (m + BENCH_EPS) / (r + BENCH_EPS)
    return {"sMPE": float(((m - r) / den).mean()), "sMAPE": float(((m - r).abs() / den).mean()),
            "sMdAPE": float(((m - r).abs() / den).median()),
            "RMSLE": float(np.sqrt((np.log(ratio.where(ratio > 0)) ** 2).mean())),
            "pairs": int(ok.sum()), "missing": missing}


def growth_error(model: pd.Series, ref: pd.Series) -> float:
    """Model minus reference compound growth rate between the first and last year (index = year)."""
    def rate(s: pd.Series) -> float:
        s = s.sort_index()
        span = s.index[-1] - s.index[0]
        if len(s) < 2 or span == 0:
            return np.nan
        return (np.log(max(s.iloc[-1], BENCH_EPS)) - np.log(max(s.iloc[0], BENCH_EPS))) / span
    return rate(model) - rate(ref)
