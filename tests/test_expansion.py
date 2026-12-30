"""esm-expand: cost arithmetic (repo env) and a tiny perfect-foresight solve (needs PyPSA and HiGHS)."""
import textwrap
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from esm.expansion import build, costs

COSTS = textwrap.dedent("""\
    technology,parameter,year,value,unit,price_year,source,url,note
    _cpi,index,2021,100,,,t,,
    _cpi,index,2024,120,,,t,,
    wind_onshore,capex,2030,1000,GBP/kW,2021,t,,
    wind_onshore,capex,2040,800,GBP/kW,2021,t,,
    wind_onshore,lifetime,2030,25,years,,t,,
    ocgt,capex,2030,500,GBP/kW,2021,t,,
    ocgt,lifetime,2030,30,years,,t,,
    ocgt,fuel,2030,30,GBP/MWh,2021,t,,
    ocgt,efficiency,2030,0.3,,,t,,
    ocgt,co2_intensity,2030,0.2,tCO2/MWh,,t,,
    battery,capex,2030,300,GBP/kW,2021,t,,
    battery,capex_energy,2030,150,GBP/kWh,2021,t,,
    battery,lifetime,2030,15,years,,t,,
    battery,efficiency,2030,0.81,,,t,,
    """)


@pytest.fixture
def table(tmp_path):
    p = tmp_path / "costs.csv"
    p.write_text(COSTS)
    return costs.load(p, 2024)


def test_restated_and_interpolated(table):
    assert costs.value(table, "wind_onshore", "capex", 2030) == pytest.approx(1200)       # CPI 100 -> 120
    assert costs.value(table, "wind_onshore", "capex", 2035) == pytest.approx(1080)       # halfway
    assert costs.value(table, "wind_onshore", "capex", 2050) == pytest.approx(960)        # held flat


def test_marginal_cost_with_carbon(table):
    assert costs.marginal_cost(table, "ocgt", 2030) == pytest.approx(36 / 0.3)
    assert costs.marginal_cost(table, "ocgt", 2030, 100) == pytest.approx((36 + 20) / 0.3)


def test_discount_weights():
    w = build.discount_weights([2030, 2035], 0.0)
    assert list(w.years) == [5, 5] and list(w.objective) == [5, 5]
    w = build.discount_weights([2030, 2040], 0.05)
    assert w.objective.iloc[0] == pytest.approx(sum(1.05 ** -k for k in range(10)))


def test_tiny_solve(tmp_path, table):
    pypsa = pytest.importorskip("pypsa")
    pytest.importorskip("highspy")
    from esm.expansion.__main__ import main
    (tmp_path / "costs.csv").write_text(COSTS)
    (tmp_path / "pot.csv").write_text("bus,carrier,p_nom_max_mw\nZ1,wind_onshore,500\nZ2,wind_onshore,1e5\nZ3,wind_onshore,1e5\n")
    (tmp_path / "cfg.yaml").write_text(textwrap.dedent("""\
        periods: [2030, 2035]
        discount_rate: 0.035
        price_year: 2024
        costs: costs.csv
        potentials: pot.csv
        solver: highs
        generators:
          wind_onshore: {carrier: wind_onshore, profile_from: [wind_onshore]}
          ocgt: {carrier: OCGT}
        storage: {battery: {}}
        boundaries: {extendable: true, default_gbp_per_mw_km: 3000, link_carriers: [DC]}
        policy:
          arm: both
          carbon_price: {gbp_per_t: {2030: 80, 2035: 120}}
          clean_share: {max_unabated: 0.05, unabated_carriers: [OCGT]}
          capacity_margin: {enabled: true, margin: 0.1, derating: {OCGT: 0.95}}
        """))
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    for i, (x, y) in enumerate([(300000, 800000), (400000, 500000)]):
        n.add("Bus", f"Z{i+1}", x=x, y=y, carrier="AC")
    n.add("Carrier", "OCGT", co2_emissions=0.2)
    n.add("Load", "L", bus="Z2", p_set=500)
    n.add("Generator", "W", bus="Z1", carrier="wind_onshore", p_nom=100, p_max_pu=0.5 + 0.3 * np.sin(np.arange(24)))
    n.add("Link", "Z1-Z2", bus0="Z1", bus1="Z2", p_nom=50, p_min_pu=-1, carrier="DC")
    n.export_to_netcdf(tmp_path / "net.nc")
    main([str(tmp_path / "net.nc"), "--config", str(tmp_path / "cfg.yaml"), "--out", str(tmp_path / "out")])
    cap = pd.read_csv(tmp_path / "out" / "capacities.csv")
    wind_z1 = cap[(cap.bus == "Z1") & (cap.carrier == "wind_onshore") & (cap.period == 2030)].total.sum()
    assert wind_z1 <= 500 + 1e-6                                 # potential holds across vintages
    assert (tmp_path / "out" / "expanded.nc").exists()
