import numpy as np
import pandas as pd
import pytest

from esm.observed.elexon import chunks
from esm.periods import detectors
from esm.periods.pipeline import _runs
from esm.validation import leakage, metrics, tidy
from datetime import date


def _tidy(values, key="generation/nuclear", freq="30min", region="GB", start="2020-01-01"):
    q, c = key.split("/")
    t = pd.date_range(start, periods=len(values), freq=freq, tz="UTC")
    return tidy.check(pd.DataFrame({"time": t, "quantity": q, "carrier": c, "region": region,
                                    "value": values, "unit": "MW",
                                    "resolution": "PT30M" if freq == "30min" else "PT1H", "source": "test"}))


def test_chunks_cover_range_without_crossing_months():
    cs = list(chunks(date(2020, 1, 25), date(2020, 3, 3), 7))
    assert cs[0] == (date(2020, 1, 25), date(2020, 1, 31))
    days = sum((b - a).days + 1 for a, b in cs)
    assert days == (date(2020, 3, 3) - date(2020, 1, 25)).days
    assert all(a.month == b.month for a, b in cs)


def test_series_resamples_by_mean_and_refuses_finer():
    df = _tidy([1.0, 3.0, 5.0, 7.0])
    s = tidy.series(df, ["generation/nuclear"], resolution="PT1H")
    assert list(s) == [2.0, 6.0]
    with pytest.raises(ValueError):
        tidy.series(df, ["generation/nuclear"], resolution="PT15M")


def test_series_incomplete_period_is_nan_not_filled():
    df = _tidy([1.0, 3.0, 5.0])                 # last hour has one half-hour only
    s = tidy.series(df, ["generation/nuclear"], resolution="PT1H")
    assert s.iloc[0] == 2.0 and np.isnan(s.iloc[1])


def test_series_missing_key_raises():
    with pytest.raises(KeyError):
        tidy.series(_tidy([1.0, 2.0]), ["generation/nuclear", "generation/coal"])


def test_leakage_overlap_and_wildcards():
    d = [leakage.Declaration("generation/*", pd.Timestamp("2020-01-01", tz="UTC"),
                             pd.Timestamp("2020-02-01", tz="UTC"), "fitted")]
    assert leakage.check(["generation/coal"], "2020-01-15", "2020-01-20", d).status == "leaked"
    assert leakage.check(["generation/coal"], "2020-02-01", "2020-03-01", d).status == "clean"  # end exclusive
    assert leakage.check(["price/wholesale"], "2020-01-15", "2020-01-20", d).status == "clean"


def test_leakage_rejects_bad_how():
    with pytest.raises(ValueError):
        leakage.Declaration("x/y", pd.Timestamp("2020", tz="UTC"), pd.Timestamp("2021", tz="UTC"), "peeked")


def test_suspicious_flags_near_perfect():
    assert leakage.suspicious({"r": 0.999, "nrmse": 0.01, "energy_ratio": 1.0})
    assert not leakage.suspicious({"r": 0.97, "nrmse": 0.2, "energy_ratio": 0.9})


def test_metrics_perfect_and_biased():
    idx = pd.date_range("2020", periods=48, freq="h", tz="UTC")
    o = pd.Series(np.sin(np.arange(48) / 4) + 2, index=idx)
    m = metrics.series_metrics(o, o)
    assert m["rmse"] == 0 and m["r"] == pytest.approx(1) and m["duration_w1"] == 0
    m2 = metrics.series_metrics(o + 1, o)
    assert m2["bias"] == pytest.approx(1) and m2["r"] == pytest.approx(1)


def test_skill_against_baseline():
    idx = pd.date_range("2020", periods=24 * 21, freq="h", tz="UTC")
    o = pd.Series(np.random.default_rng(0).normal(size=len(idx)), index=idx)
    s = metrics.skill(o, o, metrics.seasonal_naive(o))
    assert s["skill_mae"] == pytest.approx(1)


def test_runs_merges_small_gaps():
    f = np.array([0, 1, 1, 0, 1, 0, 0, 0, 1], bool)
    assert _runs(f, 1) == [(1, 5), (8, 9)]
    assert _runs(f, 0) == [(1, 3), (4, 5), (8, 9)]


def test_vmbt_finds_planted_drought():
    idx = pd.date_range("2020", periods=24 * 60, freq="h", tz="UTC")
    cf = pd.Series(0.4 + 0.05 * np.sin(np.arange(len(idx)) / 5), index=idx)
    cf.iloc[24 * 20: 24 * 24] = 0.05
    out = detectors.vmbt(cf, frac_of_mean=0.5, min_hours=24)
    flagged = out.index[out["flag"]]
    assert flagged.min() <= idx[24 * 20] and flagged.max() >= idx[24 * 24 - 1]
    assert 24 * 4 <= out["flag"].sum() < 24 * 8          # VMBT extends while the window mean stays low


def test_profile_z_flags_planted_spike():
    idx = pd.date_range("2020", periods=24 * 120, freq="h", tz="UTC")
    rng = np.random.default_rng(1)
    s = pd.Series(10 + np.sin(2 * np.pi * idx.hour / 24) + rng.normal(0, 0.1, len(idx)), index=idx)
    s.iloc[1000] += 5
    out = detectors.profile_z(s, k=4)
    assert out["flag"].iloc[1000] and out["flag"].sum() < 10


def test_benchmark_metrics_match_definitions():
    from esm.validation import metrics
    ref = pd.Series({"wind": 100.0, "gas": 50.0, "coal": 10.0})
    mod = pd.Series({"wind": 110.0, "gas": 50.0, "nuclear": 5.0})
    b = metrics.benchmark_metrics(mod, ref)
    assert b["pairs"] == 2 and b["missing"] == 2
    assert abs(b["sMPE"] - (10 / 105) / 2) < 1e-6 and abs(b["sMAPE"] - b["sMPE"]) < 1e-12
    g = metrics.growth_error(pd.Series({2030: 10.0, 2040: 20.0}), pd.Series({2030: 10.0, 2040: 10.0}))
    assert abs(g - np.log(2) / 10) < 1e-9


def test_risk_stress_events_adequacy_regret():
    from esm.validation import risk
    idx = pd.date_range("2030-01-01", periods=48, freq="h", tz="UTC")
    margin = pd.Series(5000.0, index=idx)
    margin.iloc[10:14] = 500.0          # 4 h below a 1,000 MW margin threshold
    margin.iloc[30:31] = 900.0          # 1 h
    ev = risk.stress_events(margin, 1000.0)
    assert list(ev["hours"]) == [4.0, 1.0] and ev["depth"].iloc[0] == 2000.0
    s = risk.event_summary(ev, years=1.0)
    assert s["events_per_year"] == 2 and s["max_hours"] == 4.0
    u = pd.Series(0.0, index=idx); u.iloc[[5, 6, 20]] = 100.0
    a = risk.adequacy(u, years=1.0)
    assert a["LOLE_h_per_year"] == 3 and a["EENS_MWh_per_year"] == 300 and a["LOL_events_per_year"] == 2
    c = risk.var_cvar(np.arange(1, 21), alpha=0.9)
    assert c["CVaR_0.9"] >= c["VaR_0.9"] and c["worst"] == 20
    cost = pd.DataFrame({"cheap": [10, 10, 30], "robust": [12, 12, 13]}, index=["y1", "y2", "y3"])
    r = risk.regret(cost)
    assert r.index[0] == "robust" and r.loc["cheap", "max_regret"] == 17


def test_release_bundle(tmp_path):
    import json
    from esm import release
    run = tmp_path / "runs" / "R1"
    (run / "outputs" / "S1" / "resources" / "results").mkdir(parents=True)
    (run / "outputs" / "S1" / "resources" / "results" / "S1_generation.csv").write_text("a,b\n")
    (run / "outputs" / "S1" / "config_resolved.yaml").write_text("x: 1\n")
    meta = {"run_id": "R1", "status": "success", "esm_gb": {"commit": "abc", "uncommitted_changes": 0},
            "model": {"name": "pypsa-gb"}}
    (run / "run.json").write_text(json.dumps(meta))
    release.main([str(run), "--name", "v0", "--title", "T", "--out", str(tmp_path / "rel")])
    rel = tmp_path / "rel" / "v0"
    assert (rel / "config" / "S1.yaml").exists() and (rel / "csvs" / "S1" / "S1_generation.csv").exists()
    assert "csvs/S1/S1_generation.csv" in (rel / "SHA256SUMS").read_text()
    meta["status"] = "failed"
    (run / "run.json").write_text(json.dumps(meta))
    with pytest.raises(SystemExit):
        release.main([str(run), "--name", "v1", "--title", "T", "--out", str(tmp_path / "rel")])
