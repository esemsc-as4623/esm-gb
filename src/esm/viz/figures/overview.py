"""Overview figures.

overview_fig2_stages  what each optimisation stage takes in, solves and puts out, with the alternatives
                      (DECISIONS.md, 'To Consider?') as numbered footnotes
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from esm.viz.figures.common import (
    ASSET_NC,
    ASSET_NC_BM,
    AXIS,
    INK,
    INK2,
    ROOT,
    SCOTEX_C,
    SSESP_C,
    TECH_C,
    ZONES,
    _K,
    _gb_outline,
    _icon,
    _save,
    _zone_outlines,
)


STAGES_DAY = "2020-02-16"     # Storm Dennis: the day Stage 2 turned the most Scottish wind down in 2020


def _stages_day() -> pd.DataFrame:
    """Hourly Scottish wind and English and Welsh gas on STAGES_DAY, Stage 1 schedule vs Stage 2 dispatch (MW)."""
    cache = ROOT / "runs/analysis_egu/fig_stages_day.csv"
    if cache.exists():
        return pd.read_csv(cache, index_col=0)
    import xarray as xr
    cols = {}
    for st, nc in (("s1", ASSET_NC), ("s2", ASSET_NC_BM)):
        ds = xr.open_dataset(nc)
        p = ds["generators_t_p"].to_pandas()
        p.index = pd.date_range("2020-01-01", periods=len(p), freq="h")
        car, bus = ds["generators_carrier"].to_series(), ds["generators_bus"].to_series()
        scot = bus.str.match(r"Z[1-6](_|$)")
        cols[f"wind_scot_{st}"] = p.loc[STAGES_DAY, car.str.contains("wind") & scot].sum(axis=1)
        cols[f"gas_ew_{st}"] = p.loc[STAGES_DAY, car.isin(["CCGT", "OCGT"]) & ~scot].sum(axis=1)
    df = pd.DataFrame(cols).reset_index(drop=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(cache)
    return df


def _zone_centroids() -> dict:
    """Zone name -> (lon, lat) of the mean of its largest polygon's ring."""
    cen = {}
    for f in json.loads(ZONES.read_text())["features"]:
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        cen[f["properties"]["Name_1"]] = np.asarray(max((p[0] for p in polys), key=len)).mean(0)
    return cen


# Alternatives we are willing and able to consider (DECISIONS.md, "To Consider?" = Y), keyed by decision number,
# written out without shorthand. The figure numbers them in order of appearance.
ALTERNATIVES = {
    23: "monthly maximum export limits: no caps; outages reported under REMIT (the EU Regulation on Wholesale "
        "Energy Market Integrity and Transparency); seasonal derates; hourly limits; forced outage rates; "
        "several outage years as a sensitivity, like weather years",
    18: "gas price: monthly gas price; day-ahead National Balancing Point (NBP) price; forward curves; fitted gas "
        "price; prices from ENTSO-E (European Network of Transmission System Operators for Electricity) or Ember",
    19: "efficiencies: upstream's carrier-level efficiencies; Digest of UK Energy Statistics (DUKES) fleet "
        "averages; fitted per unit; heat-rate curves",
    20: "nuclear cost: fuel-only cost; zero; fitted; a must-run constraint; with decommissioning and waste costs, "
        "as new nuclear would need in capacity expansion",
    21: "subsidies: none; Contracts for Difference (CfD) strike prices as negative bids; the full subsidy stack",
    26: "embedded generation: NESO's embedded estimates; Sheffield Solar PV_Live for solar; modelled output of the "
        "Renewable Energy Planning Database (REPD); ESPENI's embedded series minus REPD output",
    25: "performance factors: upstream's 2020 validation factors; corrected embedded accounting; factors by nation "
        "and type; bias-corrected reanalysis (Wang et al. 2025); CERRA (Copernicus European Regional Reanalysis) "
        "or another high-resolution reanalysis; no factors",
    27: "small onshore wind: exclude REPD onshore wind up to 10 MW everywhere; nowhere; another size threshold",
    24: "interconnectors: exogenous foreign prices; profiles scaled to NESO's Future Energy Scenarios (FES); a full "
        "European model; fixed flows plus a price response",
    28: "hydro: run-of-river profile; fixed observed output; pumped-storage-style storage; an inflow model",
    15: "foresight: full-year perfect foresight; 48 h windows with overlap; 7-day windows; myopic hourly",
    13: "time step: 30 min; 2, 3, 6 h; representative days or weeks; clustering with time-series aggregation "
        "(tsam); segmentation; selected evaluation periods",
    22: "price: calibration to ELEXON's market index data (MID); a scarcity adder; an operating reserve demand "
        "curve; pricing at the value of lost load",
    14: "market structure: one nodal dispatch; one zonal dispatch; three stages (day-ahead, intraday, balancing "
        "mechanism); stochastic two-stage",
    10: "spatial resolution: copperplate; NESO's boundary-reduced zones; the full network of the Electricity Ten "
        "Year Statement (ETYS, about 2,400 buses); clustered ETYS (50, 100, 200 buses); grid supply points",
    11: "topology: upstream's current topology; the topology of each solve year; ETYS future topology",
    12: "boundaries: static ETYS capability; monthly medians; daily or half-hourly observed limits; upstream's link "
        "ratings; no boundary limits; more boundaries (B4, B7, B8, EC5)",
    17: "balancing scope: embedded generation redispatchable; all units redispatchable; only units registered in "
        "the balancing mechanism",
    9: "CP30's role: a calibration target (upstream's tuned path; tested as the CP30-fitted arm); a benchmark to "
        "reproduce; ignored",
    29: "weather: several weather years; extreme years; climate-adjusted years; the full 1985-2024 sweep",
    33: "foresight: myopic (one period at a time); rolling horizon; stochastic; robust; near-optimal spaces "
        "(modelling to generate alternatives)",
}


_SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


def fig_stages(out: Path):
    """What each optimisation stage takes in and puts out, how it treats space and time, what it is compared with,
    and which alternatives we may test (numbered footnotes)."""
    import textwrap
    from matplotlib.patches import FancyBboxPatch, Rectangle
    MONO, BLUE, FILL = "DejaVu Sans Mono", "#7f9fd8", "#eef3fb"
    W = 16.0
    LM, LF = 7.2 * 1.22 / 72, 6.2 * 1.22 / 72          # line heights (inches) of main text and footnotes
    XI, WI = 0.15, 3.3
    XM, WM = 3.65, 6.85
    XO, WO = 10.7, 2.25
    XC, WC = 13.15, 2.7
    CH = {"main": lambda w: int(w / 0.058), "foot": lambda w: int(w / 0.047)}   # characters per line

    order: list[int] = []                                 # decision numbers in order of appearance

    def fn(k):
        if k not in order:
            order.append(k)
        return str(order.index(k) + 1).translate(_SUP)

    def wrap(text, w, kind="main"):
        return "\n".join(textwrap.fill(p, CH[kind](w)) for p in text.split("\n"))

    # ---- content. Items: text (footnote marks placed with fn()); planned comparisons flagged.
    S1 = dict(key="da", name="STAGE 1  DAY-AHEAD MARKET")
    S1["ins"] = [
        f"fleet: capacity per asset; {fn(23)}monthly maximum export limits (MEL) from ELEXON",
        f"operating cost: {fn(18)}daily gas price, carbon price, {fn(19)}unit efficiencies (Joint Research Centre, "
        f"JRC); {fn(20)}nuclear at £10/MWh; {fn(21)}Renewables Obligation support for renewables",
        f"demand: {fn(26)}2020 outturn of all GB consumption from ESPENI (Elexon Sum Plus Embedded Net Imports; "
        "Wilson et al. 2021): metered transmission generation plus net imports plus what embedded wind and solar "
        "supplied. Embedded wind and solar enter as generators fixed at their observed output, so the "
        "transmission-connected units meet the rest",
        f"wind and solar: hourly capacity factors from ERA5 (the European Centre for Medium-Range Weather Forecasts' "
        f"fifth reanalysis), times {fn(25)}performance factors; {fn(27)}small onshore wind farms counted once",
        f"{fn(24)}interconnectors: fixed to observed flows",
        f"{fn(28)}hydro: reservoirs with a water budget; storage: starting levels"]
    S1["sub"] = (f"{fn(14)}Copperplate: all of Great Britain (GB) is one node and the network is ignored. A "
                 f"linear program without ramp limits or unit commitment minimises the operating cost of "
                 f"meeting demand at {fn(13)}time steps Δt of 1 to 24 h, in {fn(15)}rolling daily windows with perfect foresight "
                 "of weather and demand inside each window.")
    S1["outs"] = ["schedule per asset at each time step", f"{fn(22)}GB price: cost of the last megawatt-hour",
                  "storage schedule"]
    S1["truth"] = [
        "physical notifications (PN) of balancing mechanism units (BMUs): each BMU's notified levels, averaged "
        "over each half-hour, summed over the BMUs matched to model assets, per technology, then averaged to the "
        "hour (and over each time step when comparing changes between steps)",
        "stress hours: the 1% of hours with the highest residual demand, i.e. ELEXON's initial national demand "
        "outturn minus metered wind (ELEXON generation by fuel type), half-hourly, averaged to the hour"]
    S1["planned"] = ["N2EX day-ahead price, hourly"]

    S2 = dict(key="bm", name="STAGE 2  BALANCING MECHANISM")
    S2["ins"] = [
        "Stage 1 schedule: the starting point",
        f"network: {fn(10)}20 zones; {fn(11)}30 links within GB, at upstream's nominal ratings (round values, "
        "e.g. 8 GW between Scotland and England) plus the Western high-voltage direct current (HVDC) link at "
        "2.25 GW; 5 interconnectors, flows fixed as in Stage 1",
        f"{fn(12)}boundary limits from NESO, held at their quarterly medians; missing days are interpolated "
        "in time (about 12% of hours in 2020)",
        "offer and bid prices: observed ELEXON prices for the 152 generators that upstream's own BMU mapping links "
        "to BMUs with 2020 prices; observed medians per technology for the rest; derived from operating cost where "
        "no price exists or a median exceeds £500/MWh",
        f"{fn(17)}held at Stage 1: demand, interconnector flows, embedded wind and solar (turn-down only, at a "
        "penalty price)",
        "storage: ends each day near its Stage 1 level"]
    S2["sub"] = ("20 zones joined by links, with NESO limits on the total flow across two boundaries. Starts "
                 "from the Stage 1 schedule and minimises the cost of the offers (more output) and bids (less "
                 "output) needed to respect the network.")
    S2["outs"] = ["physical output per asset", "accepted offers and bids per unit and zone (2020: 7.2 TWh each "
                  "way, £540 million)", "curtailment", "boundary flows, zonal prices"]
    S2["truth"] = [
        "settlement-metered output per BMU (ELEXON dataset B1610), summed over 2020 per matched asset and region",
        "regional generation of the Department for Energy Security and Net Zero (DESNZ), annual, minus the "
        "metered output of the region's BMUs: the generation of assets with no BMU (renewables only)"]
    S2["planned"] = ["accepted bids and offers per BMU (ELEXON bid-offer acceptance levels, BOALF)",
                     "NESO boundary flows, half-hourly"]

    S3 = dict(key="cx", name="CAPACITY EXPANSION  (esm-expand)")
    S3["ins"] = [
        f"future fleet and demand built by PyPSA-GB: 2030 from {fn(9)}NESO's Clean Power 2030 (CP30), 2035 from "
        "NESO's Future Energy Scenarios (FES)",
        f"{fn(29)}weather: 2013 for every future year",
        "candidates: onshore and offshore wind, solar, gas turbines, batteries, long-duration storage, more "
        "transfer capacity on any link",
        "three builds of the same pathway: vanilla (upstream's defaults), calibrated (fitted to 2020 outturn and "
        "metered data) and CP30-fitted (upstream's settings fitted to reproduce CP30)",
        "annualised investment costs; discount rate 3.5%",
        "policy: a carbon price, or CP30's limit of at most 5% of GB generation from unabated fossil plants (gas, "
        "coal, oil, combined heat and power), or both",
        "links crossing B6 at their ETYS capability, times a derate carried over from the backtest (1 in the "
        "vanilla arm)"]
    S3["sub"] = (f"The zonal network of Stage 2. Minimises investment plus operating cost of all investment "
                 f"periods in one linear program: what to build, where and when, and how to run it, decided "
                 f"together with {fn(33)}perfect foresight; operation at {fn(13)}hourly steps.")
    S3["outs"] = ["capacity built per technology and zone, per period",
                  "transfer capacity added per link (MW), e.g. across B6: the network reinforcement the plan needs",
                  "dispatch, flows, curtailment"]
    S3["truth"] = ["CP30 and FES: intercomparison", "the three builds against each other: what calibrating to "
                   "outturn, or fitting to CP30, does to the plan"]
    S3["planned"] = ["held-out weather years: stress test"]

    # footnote numbers used by each panel, in order
    import re
    inv = {str(i + 1).translate(_SUP): k for i, k in enumerate(order)}

    def marks(texts):
        seen = []
        for t in texts:
            for m in re.findall(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+", t):
                if inv[m] not in seen:
                    seen.append(inv[m])
        return seen

    def notes(keys, w):
        return [wrap(f"{order.index(k) + 1}  {ALTERNATIVES[k]}", w, "foot") for k in keys]

    SCHEM = 2.75                                   # schematic height inside the model box (inches)
    for L in (S1, S2, S3):
        L["ins_w"] = [wrap(t, WI - 0.25) for t in L["ins"]]
        L["ins_n"] = notes(marks(L["ins"]), WI - 0.25)
        L["sub_w"] = wrap(L["sub"], WM - 1.2)
        L["mod_n"] = notes(marks([L["sub"]]), WM - 0.3)
        L["outs_w"] = [wrap(t, WO - 0.25) for t in L["outs"]]
        L["outs_n"] = notes(marks(L["outs"]), WO - 0.25)
        L["truth_w"] = [wrap(t, WC - 0.25) for t in L["truth"]]
        L["plan_w"] = [wrap(t, WC - 0.25) for t in L["planned"]]

        def hgt(main, foot, gap=0.09):
            return (0.2 + sum(LM * (t.count("\n") + 1) + gap for t in main)
                    + (0.1 + sum(LF * (t.count("\n") + 1) + 0.04 for t in foot) if foot else 0))
        h_model = 0.45 + LM * (L["sub_w"].count("\n") + 1) + 0.15 + SCHEM + (
            0.1 + sum(LF * (t.count("\n") + 1) + 0.04 for t in L["mod_n"]) if L["mod_n"] else 0)
        L["h"] = max(hgt(L["ins_w"], L["ins_n"]), h_model, hgt(L["outs_w"], L["outs_n"]),
                     hgt(L["truth_w"], L["plan_w"]) + 0.1) + 0.1

    TOP, GAP = 2.4, 0.42
    H = TOP + sum(L["h"] for L in (S1, S2, S3)) + 2 * GAP + 0.75
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")

    def box(x, y, w, h, ec=AXIS, fc="white", lw=1.0, r=0.06, z=2):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}", fc=fc, ec=ec, lw=lw,
                                    zorder=z))

    def arrow(x0, y0, x1, y1, c=INK2, lw=1.2, z=3, style="-|>"):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0), zorder=z,
                    arrowprops=dict(arrowstyle=style, color=c, lw=lw, shrinkA=0, shrinkB=0))

    def inset(x, y, w, h):
        return fig.add_axes([x / W, y / H, w / W, h / H])

    def gb_map(a):
        _gb_outline(a, east=2.6)
        a.set_xlim(-7.9 * _K, 2.6 * _K); a.set_ylim(49.85, 59.0); a.set_anchor("W")

    def column(x, w, yt, main, foot=(), planned=(), size=7.2):
        y = yt - 0.15
        for t in main:
            ax.text(x + 0.12, y, t, fontsize=size, color=INK, va="top", linespacing=1.22)
            y -= LM * (t.count("\n") + 1) + 0.09
        for t in planned:
            ax.text(x + 0.12, y, t + " (planned)", fontsize=size, color=INK2, style="italic", va="top",
                    linespacing=1.22)
            y -= LM * (t.count("\n") + 1) + 0.09
        return y

    def footnotes(x, y_bottom, foot):
        y = y_bottom + 0.08
        for t in reversed(foot):
            n = t.count("\n") + 1
            ax.text(x + 0.12, y, t, fontsize=6.2, color=INK2, style="italic", va="bottom", linespacing=1.22)
            y += LF * n + 0.04
        return y

    # ---- the real GB sequence, for orientation
    yT = H - 0.25
    ax.text(0.15, yT - 0.2, "In GB", fontsize=13, color=INK, va="center")
    steps = [("day before, 11:00", "day-ahead auctions: N2EX\n(Nord Pool) and EPEX SPOT\n(European Power Exchange)"),
             ("up to 1 h before", "intraday trading"),
             ("gate closure, 1 h before", "final physical notification (PN):\neach unit's planned output"),
             ("last hour and delivery", "balancing mechanism: the National\nEnergy System Operator (NESO)\naccepts "
              "offers (more output)\nand bids (less output)"),
             ("delivery", "settlement-metered output\n(ELEXON dataset B1610)"),
             ("after", "settlement and\nimbalance price")]
    sx0, sw = 1.5, 2.42
    for k, (when, what) in enumerate(steps):
        x = sx0 + k * sw
        box(x, yT - 1.05, sw - 0.2, 1.0)
        ax.text(x + 0.09, yT - 0.15, when, fontsize=7.3, color=INK2, va="center")
        ax.text(x + 0.09, yT - 0.3, what, fontsize=7.5, color=INK, va="top", linespacing=1.15)
        if k < len(steps) - 1:
            arrow(x + sw - 0.2, yT - 0.55, x + sw, yT - 0.55, c=AXIS)
    for (k0, k1, lab) in ((0, 2, "Stage 1 stands for the market's position at gate closure"),
                          (3, 4, "Stage 2 stands for the balancing mechanism")):
        x0_, x1_ = sx0 + k0 * sw, sx0 + k1 * sw + sw - 0.2
        ax.plot([x0_, x0_, x1_, x1_], [yT - 1.15, yT - 1.22, yT - 1.22, yT - 1.15], color=BLUE, lw=1.2)
        ax.text((x0_ + x1_) / 2, yT - 1.38, lab, fontsize=7.8, color=INK, ha="center", va="center")
    yH = H - 2.05
    for x, h in ((XI, "Inputs"), (XM, "Optimisation: a linear program in PyPSA (Python for Power System Analysis), "
                  "solved with Gurobi"), (XO, "Outputs"), (XC, "Compared with")):
        ax.text(x, yH, h, fontsize=10, color=INK, va="center")

    # ---- lanes
    y1 = H - TOP
    for L in (S1, S2, S3):
        h = L["h"]; y0 = y1 - h
        L["top"], L["y0"] = y1, y0
        box(XI, y0, WI, h)
        column(XI, WI, y1, L["ins_w"]); footnotes(XI, y0, L["ins_n"])
        box(XM, y0, WM, h, ec=BLUE, fc=FILL, lw=1.2)
        ax.text(XM + 0.12, y1 - 0.2, L["name"], family=MONO, fontsize=9.5, fontweight="bold", color=INK, va="center")
        ax.text(XM + 0.12, y1 - 0.38, L["sub_w"], fontsize=7.2, color=INK2, va="top", linespacing=1.22)
        L["schem_top"] = y1 - 0.45 - LM * (L["sub_w"].count("\n") + 1) - 0.1
        L["schem_bot"] = footnotes(XM, y0, L["mod_n"]) if L["mod_n"] else y0 + 0.08
        _icon(fig.add_axes([(XM + WM - 0.6) / W, (y1 - 0.6) / H, 0.48 / W, 0.48 / H]), L["key"])
        box(XO, y0, WO, h)
        column(XO, WO, y1, L["outs_w"]); footnotes(XO, y0, L["outs_n"])
        box(XC, y0, WC, h, ec=INK2)
        column(XC, WC, y1, L["truth_w"], planned=L["plan_w"])
        for xa, xb in ((XI + WI, XM), (XM + WM, XO), (XO + WO, XC)):
            arrow(xa, y0 + h / 2, xb, y0 + h / 2, c=INK2)
        y1 = y0 - GAP

    cen = _zone_centroids()
    buses = set(pd.read_csv(ROOT / "build/PyPSA-GB/data/network/zonal/buses.csv").iloc[:, 0])
    links = pd.read_csv(ROOT / "models/pypsa-gb/overlay/config/esm/zonal_links_2020.csv")
    zs = [z for z in cen if z in buses]
    ics = [((1.35, 51.05), (2.5, 50.75)), ((1.45, 51.35), (2.55, 51.45)), ((1.6, 51.75), (2.6, 52.1)),
           ((-4.4, 53.3), (-6.4, 53.3)), ((-4.9, 54.9), (-6.6, 55.0))]

    def ic_stubs(a):
        for (x0, y0_), (x1, y1_) in ics:
            a.annotate("", xy=(x1 * _K, y1_), xytext=(x0 * _K, y0_),
                       arrowprops=dict(arrowstyle="<|-|>", color=INK2, lw=0.8, shrinkA=0, shrinkB=0,
                                       mutation_scale=6))

    def network(a, hl):
        _zone_outlines(a)
        for _, r in links.iterrows():
            if r.bus0 not in buses or r.bus1 not in buses:
                continue
            (xa, ya), (xb, yb) = cen[r.bus0], cen[r.bus1]
            c = hl.get(r["name"], INK2)
            a.annotate("", xy=(xb * _K, yb), xytext=(xa * _K, ya), zorder=3,
                       arrowprops=dict(arrowstyle="-", color=c, lw=2.2 if r["name"] in hl else 0.4 + r.p_nom / 4000,
                                       shrinkA=0, shrinkB=0,
                                       connectionstyle="arc3,rad=0.35" if r["name"] == "WHVDC" else "arc3",
                                       ls=(0, (2, 1)) if r.carrier == "DC" else "-"))
        a.scatter([cen[z][0] * _K for z in zs], [cen[z][1] for z in zs], s=8, color=INK, zorder=4)

    def legend_line(x, y, c, text, lw=2.2):
        ax.plot([x, x + 0.22], [y, y], color=c, lw=lw)
        ax.text(x + 0.28, y, text, fontsize=6.6, color=INK, va="center", linespacing=1.15)

    # ---- Stage 1: one node; rolling windows
    L = S1; ys0, ys1 = L["schem_bot"], L["schem_top"]
    a = inset(XM + 0.1, ys0 + 0.45, 2.0, ys1 - ys0 - 0.5); gb_map(a)
    a.scatter([-1.6 * _K], [53.6], s=200, color=BLUE, ec=INK, lw=0.8, zorder=5)
    ic_stubs(a)
    ax.text(XM + 0.12, ys0 + 0.05, "circle: the one node, holding all generation\nand demand; arrows: "
            "interconnectors, fixed flows", fontsize=6.6, color=INK2, va="bottom", linespacing=1.15)
    x0t, hw = XM + 2.75, 0.042                     # inches per hour
    ly = ys1 - 0.18
    ax.add_patch(Rectangle((x0t, ly - 0.08), 0.25, 0.16, fc=BLUE, ec="none", zorder=3))
    ax.text(x0t + 0.32, ly, "24 hours, Δt per step", fontsize=6.8, color=INK, va="center")
    ax.add_patch(Rectangle((x0t + 1.55, ly - 0.08), 0.25, 0.16, fc="white", ec=BLUE, lw=0.8, hatch="////", zorder=3))
    ax.text(x0t + 1.87, ly, f"{fn(15)}the next 24 h at 6 h steps:\nlook-ahead, then discarded", fontsize=6.8,
            color=INK, va="center", linespacing=1.15)
    arrow(x0t, ly - 0.32, x0t + 0.25, ly - 0.32, c=INK2, lw=0.8)
    ax.text(x0t + 0.32, ly - 0.32, "the next window starts from the last kept hour (storage level carried over)",
            fontsize=6.8, color=INK, va="center")
    rows = [ys1 - 0.85 - 0.5 * k for k in range(3)]
    for k, yr in enumerate(rows):
        xs = x0t + k * 24 * hw
        ax.add_patch(Rectangle((xs, yr), 24 * hw - 0.01, 0.22, fc=BLUE, ec="none", zorder=3))
        for j in range(4):
            ax.add_patch(Rectangle((xs + 24 * hw + j * 6 * hw, yr), 6 * hw - 0.02, 0.22, fc="white", ec=BLUE,
                                   lw=0.8, hatch="////", zorder=3))
        ax.text(x0t - 0.08, yr + 0.11, ["d", "d+1", "d+2"][k], fontsize=7, color=INK2, ha="right", va="center")
        if k < 2:
            arrow(xs + 24 * hw - 0.02, yr - 0.01, xs + 24 * hw + 0.02, rows[k + 1] + 0.23, c=INK2, lw=0.8)
    for d in range(5):
        xt = x0t + d * 24 * hw
        ax.plot([xt, xt], [rows[2] - 0.08, rows[2] - 0.03], color=INK2, lw=0.6)
        ax.text(xt, rows[2] - 0.1, "t₀" if d == 0 else f"+{24 * d} h", fontsize=6.5, color=INK2, ha="center",
                va="top")
    ax.text(x0t, rows[2] - 0.35, "solved for Δt = 1, 2, 3, 4, 6, 12 and 24 hours", fontsize=6.8, color=INK2,
            va="top")

    # ---- Stage 2: zones, links, boundaries; independent days; one real day of redispatch
    L = S2; ys0, ys1 = L["schem_bot"], L["schem_top"]
    a = inset(XM + 0.1, ys0 + 0.95, 2.0, ys1 - ys0 - 1.0); gb_map(a)
    network(a, {"Z7-Z6": SCOTEX_C, "WHVDC": SCOTEX_C, "Z5-Z3": SSESP_C}); ic_stubs(a)
    legend_line(XM + 0.12, ys0 + 0.82, SCOTEX_C, "SCOTEX (B6), Scotland to England: 4.2–5.1 GW")
    legend_line(XM + 0.12, ys0 + 0.5, SSESP_C, "SSE-SP, between the Scottish and Southern\nElectricity Networks "
                "and SP (ScottishPower)\nEnergy Networks areas: 2.0–2.45 GW")
    ax.text(XM + 0.12, ys0 + 0.05, "dots: zones; lines: links (width: rating; dashed: direct current)",
            fontsize=6.6, color=INK2, va="bottom")
    x0t = XM + 3.45
    for k in range(3):
        xs = x0t + k * 24 * hw
        ax.add_patch(Rectangle((xs, ys1 - 0.42), 24 * hw - 0.03, 0.2, fc=BLUE, ec="none", zorder=3))
        ax.text(xs + 12 * hw, ys1 - 0.47, ["d", "d+1", "d+2"][k], fontsize=6.5, color=INK2, ha="center", va="top")
    ax.text(x0t, ys1 - 0.15, "each day solved on its own at 1 h steps, no look-ahead", fontsize=6.8, color=INK,
            va="center")
    df = _stages_day() / 1e3
    b = inset(XM + 3.5, ys0 + 0.3, 1.65, ys1 - ys0 - 1.15)
    hrs = np.arange(len(df))
    for col, c, lab in (("wind_scot", TECH_C["wind_on"], "Scottish wind"),
                        ("gas_ew", TECH_C["gas"], "gas, England and Wales")):
        b.plot(hrs, df[f"{col}_s1"], color=c, lw=1.0, ls=(0, (3, 2)))
        b.plot(hrs, df[f"{col}_s2"], color=c, lw=1.6)
        b.fill_between(hrs, df[f"{col}_s1"], df[f"{col}_s2"], color=c, alpha=0.18, lw=0)
        b.text(0.4, 11.3 if col == "wind_scot" else 1.1, lab, fontsize=6.3, color=INK, ha="left", va="center")
    b.set_xlim(0, 23); b.set_ylim(0, 12); b.set_xticks([0, 6, 12, 18, 23], ["00", "06", "12", "18", "23"])
    b.set_ylabel("GW", fontsize=6.8); b.tick_params(labelsize=6.3)
    for s in ("top", "right"):
        b.spines[s].set_visible(False)
    b.set_facecolor("none")
    ax.text(XM + 5.3, ys1 - 0.75, "16 February 2020 (Storm\nDennis), from the shared\nrun. Dashed: Stage 1\n"
            "schedule; solid: Stage 2\noutput.\n\nScottish wind is turned\ndown (bids) because the\nboundaries are "
            "full, and\ngas in England and Wales\nis turned up (offers) to\nreplace it.", fontsize=6.5, color=INK,
            va="top", linespacing=1.2)

    # ---- capacity expansion: the zonal network; where and when capacity is added
    L = S3; ys0, ys1 = L["schem_bot"], L["schem_top"]
    a = inset(XM + 0.1, ys0 + 0.6, 2.0, ys1 - ys0 - 0.65); gb_map(a)
    network(a, {"Z7-Z6": SCOTEX_C, "WHVDC": SCOTEX_C})
    legend_line(XM + 0.12, ys0 + 0.35, SCOTEX_C, "B6 at ETYS capability: 10.2 GW in 2030,\n19.3 GW in 2035; "
                "more can be built")
    ax.text(XM + 0.12, ys0 + 0.02, "capacity and links can be added in every zone", fontsize=6.6, color=INK2,
            va="bottom")
    zones_ = ["North Scotland", "South Scotland", "North England", "Midlands", "London and South East"]
    periods = [2030, 2035, 2040, 2045, 2050]
    mx0, cw, rh = XM + 3.35, 0.44, 0.27
    ytop = ys1 - 0.62
    # period header: each column runs one weather year, hourly, weighted by the years it stands for
    for j, p in enumerate(periods):
        planned = p > 2035
        x = mx0 + j * cw
        ax.add_patch(Rectangle((x + 0.03, ytop + 0.06), cw - 0.06, 0.14, fc="white" if planned else BLUE,
                               ec=AXIS if planned else BLUE, lw=0.8, ls=(0, (2, 2)) if planned else "-", zorder=3))
        ax.text(x + cw / 2, ytop + 0.27, str(p), fontsize=6.8, color=INK2 if planned else INK, ha="center",
                va="bottom")
    ax.text(mx0 - 0.08, ytop + 0.13, "operation:\none weather year\nat 1 h steps,\nstanding for 5 years",
            fontsize=6.3, color=INK2, ha="right", va="center", linespacing=1.1)
    rng = np.random.default_rng(3)
    shade = rng.random((len(zones_), 2)) > 0.45
    shade[0, 0] = shade[3, 1] = True
    for i, z in enumerate(zones_):
        y = ytop - 0.08 - (i + 1) * rh
        ax.text(mx0 - 0.08, y + rh / 2, z, fontsize=6.5, color=INK, ha="right", va="center")
        for j, p in enumerate(periods):
            planned = p > 2035
            on = (not planned) and shade[i, j]
            ax.add_patch(Rectangle((mx0 + j * cw + 0.03, y + 0.03), cw - 0.06, rh - 0.06,
                                   fc=BLUE if on else "white", ec=AXIS, lw=0.6,
                                   ls=(0, (2, 2)) if planned else "-", zorder=3))
    yb = ytop - 0.08 - len(zones_) * rh
    ax.plot([mx0 + 0.03, mx0 + 0.03, mx0 + 2 * cw - 0.03, mx0 + 2 * cw - 0.03],
            [yb - 0.05, yb - 0.12, yb - 0.12, yb - 0.05], color=BLUE, lw=1.2)
    ax.text(mx0 + cw, yb - 0.17, "one problem: 2030 and 2035\ntogether (perfect foresight)", fontsize=6.5,
            color=INK, ha="center", va="top", linespacing=1.15)
    ax.text(mx0 + 3.5 * cw, yb - 0.17, "planned: to 2050\nin 5-year steps", fontsize=6.5, color=INK2,
            ha="center", va="top", linespacing=1.15)
    ax.text(mx0 + 5 * cw + 0.12, ytop - 0.05, "shaded: new capacity\nbuilt in that zone\nand period, kept for\n"
            "its lifetime\n(illustrative cells,\nnot results)", fontsize=6.5, color=INK, va="top", linespacing=1.2)

    # ---- Stage 1 schedule feeds Stage 2
    ym = S1["y0"] - GAP / 2
    ax.plot([XO + WO / 2, XO + WO / 2, XI + WI / 2], [S1["y0"], ym, ym], color=BLUE, lw=1.4, zorder=1)
    arrow(XI + WI / 2, ym, XI + WI / 2, S2["top"], c=BLUE, lw=1.4)
    ax.text((XI + XO + WO) / 2, ym + 0.03, "the Stage 1 schedule is Stage 2's starting point", fontsize=7.8,
            color=INK, ha="center", va="bottom")
    ax.text(0.15, 0.4,
            "Studies: the dispatch study (formulation arms A to D) runs Stage 1 only; the network study (rungs N0 to "
            "N2h) runs Stage 1, then Stage 2. Stage 2 is not post-processing: it re-optimises the Stage 1 schedule "
            "on the network. Neither stage sees\nforecast error. Stage 2 redispatches only to respect network "
            "limits: the real balancing mechanism also balances energy (forecast errors, plant trips), holds "
            "reserve and manages boundaries in England and Wales that are not modelled.\nObserved ELEXON prices "
            "make Stage 2 a reconstruction of a past year; they are not available for future years. All values are "
            "for 2020. Numbered footnotes: alternatives we may test (DECISIONS.md), in italics at the foot of each "
            "panel.",
            fontsize=7.2, color=INK2, va="center", linespacing=1.45)
    _save(fig, out, "overview_fig2_stages")
