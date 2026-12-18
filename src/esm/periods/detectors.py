"""Out-of-distribution detectors for hourly GB system series.

Every detector has the same shape:  detector(series, **params) -> DataFrame indexed like the series
with columns
    score   signed anomaly score (robust z units where possible; sign = above/below normal)
    flag    bool, the period is anomalous under this method
so any detector can be run on any signal and their flags combined (pipeline.py).

Methods
    quantile      plain extremes: above the q-th / below the (1-q)-th quantile. The naive baseline.
    profile_z     residual from a climatology (mean of the same hour-of-day x day type x month, where
                  bank holidays count as non-working days),
                  robust z-scored per hour-of-day; flag |z| > k.
    mstl          MSTL decomposition (statsmodels; daily and weekly seasonality, trend window ~ a month
                  so the annual cycle goes to trend); flag robust |z| of the remainder > k.
    ewma          EWMA of a residual (from profile_z by default), scaled by its own robust spread
                  (autocorrelation-safe); flags SUSTAINED departures (multi-day events), not single spikes.
    prophet       Prophet (daily, weekly, yearly seasonality); flag observations outside the
                  (1 - alpha) prediction interval; score = residual / half-interval width.
    vmbt          Variable-duration mean-below-threshold drought detection (Kittel & Schill,
                  arXiv:2402.06758) on a capacity factor; flags hours inside drought events.

All randomness is seeded; all parameters come from the pipeline config.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _robust_z(x: pd.Series) -> pd.Series:
    med = x.median()
    mad = (x - med).abs().median() * 1.4826
    return (x - med) / (mad if mad > 0 else x.std() or 1.0)


def _out(score: pd.Series, flag: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"score": score.astype(float), "flag": flag.fillna(False).astype(bool)})


def _side(score: pd.Series, k: float, side: str) -> pd.Series:
    if side == "high":
        return score > k
    if side == "low":
        return score < -k
    return score.abs() > k


# -- methods -----------------------------------------------------------------------------------

def quantile(s: pd.Series, q: float = 0.99, side: str = "both") -> pd.DataFrame:
    hi, lo = s.quantile(q), s.quantile(1 - q)
    score = _robust_z(s)
    flag = (s > hi) if side == "high" else (s < lo) if side == "low" else (s > hi) | (s < lo)
    return _out(score, flag)


def non_working(idx: pd.DatetimeIndex) -> np.ndarray:
    """Weekends and England & Wales bank holidays (local date), so holidays are not anomalies."""
    import holidays

    local = idx.tz_convert("Europe/London")
    bank = holidays.country_holidays("GB", subdiv="ENG", years=range(local.year.min(), local.year.max() + 1))
    return (local.day_of_week >= 5) | np.isin(local.date, list(bank))


def climatology(s: pd.Series) -> pd.Series:
    """Mean of the same hour-of-day, day type (working / weekend or bank holiday) and month."""
    idx = s.index
    key = [idx.month, idx.hour, non_working(idx)]
    return s.groupby(key).transform("mean")


def profile_z(s: pd.Series, k: float = 3.0, side: str = "both") -> pd.DataFrame:
    resid = s - climatology(s)
    score = resid.groupby(s.index.hour).transform(_robust_z)
    return _out(score, _side(score, k, side))


def mstl(s: pd.Series, k: float = 3.5, side: str = "both", periods=(24, 168),
         trend_hours: int = 24 * 31) -> pd.DataFrame:
    from statsmodels.tsa.seasonal import MSTL

    x = s.interpolate(limit=6).dropna()
    res = MSTL(x, periods=list(periods), stl_kwargs={"trend": trend_hours + (1 - trend_hours % 2),
                                                     "robust": True}).fit()
    score = _robust_z(res.resid).reindex(s.index)
    return _out(score, _side(score, k, side))


def ewma(s: pd.Series, lam: float = 0.05, L: float = 3.0, side: str = "both",
         base: str = "profile") -> pd.DataFrame:
    resid = (s - climatology(s)) if base == "profile" else s - s.mean()
    z = _robust_z(resid)
    e = z.ewm(alpha=lam, adjust=False).mean()
    # The textbook limit L*sqrt(lam/(2-lam)) assumes independent inputs; hourly residuals are strongly
    # autocorrelated, so the EWMA varies far more and that limit flagged 20-50% of hours. Scale the EWMA
    # by its own robust spread instead: flag |robust z of the EWMA| > L.
    score = _robust_z(e) / L
    return _out(score, _side(score, 1.0, side))


def prophet(s: pd.Series, alpha: float = 0.01, side: str = "both", seed: int = 0) -> pd.DataFrame:
    import logging

    from prophet import Prophet

    logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
    df = pd.DataFrame({"ds": s.index.tz_convert(None), "y": s.values}).dropna()
    m = Prophet(daily_seasonality=True, weekly_seasonality=True, yearly_seasonality=True,
                interval_width=1 - alpha, uncertainty_samples=200)
    m.add_country_holidays(country_name="UK")
    np.random.seed(seed)
    m.fit(df)
    fc = m.predict(df[["ds"]])
    half = (fc["yhat_upper"] - fc["yhat_lower"]).values / 2
    score = pd.Series((df["y"].values - fc["yhat"].values) / np.where(half > 0, half, np.nan),
                      index=s.index[s.notna()]).reindex(s.index)
    return _out(score, _side(score, 1.0, side))


def _longest_window_below(x: np.ndarray, thr: float) -> np.ndarray:
    """For each start i, the exclusive end k of the longest window x[i:k] with mean < thr."""
    S = np.concatenate(([0.0], np.cumsum(x - thr)))
    M = np.minimum.accumulate(S[::-1])[::-1]
    k = np.searchsorted(M, S[:-1], side="left") - 1
    starts = np.arange(len(x))
    return np.where(k > starts, k, starts)


def droughts(cf: pd.Series, threshold: float, min_hours: int = 24) -> pd.DataFrame:
    """VMBT events (longest non-overlapping windows with mean CF below threshold)."""
    cf = cf.dropna().astype(float)
    x = cf.to_numpy()
    ends = _longest_window_below(x, threshold)
    lengths = ends - np.arange(len(x))
    cand = np.where(lengths >= min_hours)[0]
    taken = np.zeros(len(x), dtype=bool)
    events = []
    for i in cand[np.argsort(-lengths[cand], kind="stable")]:
        k = ends[i]
        if taken[i:k].any():
            continue
        taken[i:k] = True
        seg = x[i:k]
        events.append({"start": cf.index[i], "end": cf.index[k - 1], "hours": int(k - i),
                       "mean_cf": float(seg.mean()), "min_cf": float(seg.min()),
                       "deficit_cf_h": float(np.clip(threshold - seg, 0, None).sum())})
    return pd.DataFrame(events).sort_values("start").reset_index(drop=True) if events else pd.DataFrame()


def vmbt(cf: pd.Series, frac_of_mean: float = 0.5, min_hours: int = 24) -> pd.DataFrame:
    thr = frac_of_mean * cf.mean()
    ev = droughts(cf, thr, min_hours)
    flag = pd.Series(False, index=cf.index)
    score = pd.Series(0.0, index=cf.index)
    for _, e in ev.iterrows():
        flag.loc[e["start"]:e["end"]] = True
        score.loc[e["start"]:e["end"]] = -e["hours"] / 24.0          # negative: a shortage; |score| = days
    return _out(score, flag)


METHODS = {"quantile": quantile, "profile_z": profile_z, "mstl": mstl, "ewma": ewma,
           "prophet": prophet, "vmbt": vmbt}
