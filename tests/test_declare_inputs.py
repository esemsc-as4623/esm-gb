import importlib.util
from pathlib import Path

import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location(
    "declare_inputs", Path(__file__).resolve().parents[1] / "models/pypsa-gb/declare_inputs.py")
di = importlib.util.module_from_spec(spec)
spec.loader.exec_module(di)


def test_rules_resolve_against_config():
    cfg = {"modelled_year": 2021, "demand_year": 2021, "timestep_minutes": 60,
           "solve_period": {"enabled": True, "start": "2021-02-01 00:00", "end": "2021-02-07 23:00"},
           "marginal_costs": {"empirical_calibration": {"enabled": True}}, "market": {"enabled": False}}
    rules = [
        {"key": "demand/*", "when": {"historical": True}, "period": "year:demand_year", "how": "direct"},
        {"key": "price/wholesale", "when": {"marginal_costs.empirical_calibration.enabled": True},
         "period": "solve+-9d", "how": "fitted"},
        {"key": "bm/*", "when": {"market.enabled": True}, "period": "solve", "how": "direct"},
    ]
    d = {x["key"]: x for x in di.declare("S", cfg, rules)}
    assert set(d) == {"demand/*", "price/wholesale"}
    assert d["demand/*"]["start"].startswith("2021-01-01")
    assert pd.Timestamp(d["price/wholesale"]["start"]) == pd.Timestamp("2021-01-23", tz="UTC")
    assert pd.Timestamp(d["price/wholesale"]["end"]) == pd.Timestamp("2021-02-17", tz="UTC")


def test_missing_config_path_is_an_error():
    rule = {"key": "x/*", "when": {"old_top_level_key.enabled": True}, "period": "solve", "how": "direct"}
    with pytest.raises(KeyError, match="old_top_level_key"):
        di.declare("S", {"modelled_year": 2020}, [rule])
