"""Stage 2: reconcile the two sides of the trade and estimate generating capacity.

Method
------
Comtrade records value and weight, not capacity. We convert China's export *weight*
to capacity (GW) using a year-specific "specific power" in watts per kilogram,
calibrated on China's exports to the whole world:

    W/kg (year) = China's total module exports in GW (InfoLink, from customs data)
                  / China's total module export net weight (Comtrade)

    Pakistan GW (year) = China->Pakistan net weight x W/kg (year)

Uncertainty: panels sent to Pakistan may be heavier or lighter per watt than China's
export average (different technology mix), so we report a range of +/- SPECIFIC_POWER_BAND
around the central estimate. The calibrated ratios vary by about this much between years
(17.6-20.4 W/kg) and match datasheet values for current modules (about 18-21 W/kg).

Cross-check: an independent value-based estimate divides China->Pakistan export value by
China's average export price per watt (world value / world GW).

Only China's weights are used: Pakistan's weights are derived from value by Comtrade
(see validation report), so carry no information about volume.

Estimates start in 2022. Before then, PV modules share a code with PV cells, LEDs and
other devices, and China's 2021 weights are themselves estimated by Comtrade: the 2021
calibration gives an implausible 14 W/kg against 17.6-20.4 W/kg for 2022-2025.
"""
from __future__ import annotations

import pandas as pd

from .config import ROOT

SPECIFIC_POWER_BAND = 0.10       # +/- 10% around the calibrated W/kg
CIF_FOB_MARGIN = (0.0, 0.10)     # freight + insurance: imports (CIF) normally 0-10% above exports (FOB)
FIRST_ESTIMATE_YEAR = 2022       # first year with a modules-only code and reported weights
CALIBRATION_FILE = ROOT / "data" / "reference" / "china_module_exports_gw.csv"


def solar_series(df: pd.DataFrame, freq: str, reporter: str, partner: str, flow: str) -> pd.DataFrame:
    """Solar series across the HS change: 854140 before 2022 (combined PV+LED),
    854143 (modules) from 2022. Months a reporter still filed under 854140 in 2022
    are added to the 854143 series so the year is complete."""
    x = df[(df["freq"] == freq) & (df["reporter"] == reporter) & (df["partner"] == partner)
           & (df["flow"] == flow) & df["hs_code"].isin(["854140", "854143"])].copy()
    pre = x[(x["year"] < 2022) & (x["hs_code"] == "854140")]
    post = x[(x["year"] >= 2022)]
    if freq == "A":
        # annual 2022 for a mid-year switcher contains both codes: sum them
        post = (post.groupby(["year", "period"], as_index=False)
                    .agg(value_usd=("value_usd", "sum"), net_weight_kg=("net_weight_kg", "sum"),
                         codes=("hs_code", lambda s: "+".join(sorted(s)))))
    else:
        post = post.assign(codes=post["hs_code"])
    pre = pre.assign(codes=pre["hs_code"])
    keep = ["year", "period", "value_usd", "net_weight_kg", "codes"] + (["month"] if freq == "M" else [])
    out = pd.concat([pre[keep], post[[c for c in keep if c in post.columns]]], ignore_index=True)
    out["combined_code"] = out["codes"].str.contains("854140")
    return out.sort_values("period").reset_index(drop=True)


def annual_best(df: pd.DataFrame, reporter: str, partner: str, flow: str) -> pd.DataFrame:
    """Annual totals for the solar series. Where all 12 months exist, sum the monthly
    records (this captures mid-year code switches that the annual record misses);
    otherwise use the annual record."""
    m = solar_series(df, "M", reporter, partner, flow)
    a = solar_series(df, "A", reporter, partner, flow)
    rep = df[(df["freq"] == "A") & (df["reporter"] == reporter) & (df["partner"] == partner)
             & (df["flow"] == flow) & df["hs_code"].isin(["854140", "854143"])]
    reported = rep.groupby("year")["is_reported"].all().rename("reported_by_country")
    mg = (m.groupby("year")
            .agg(value_usd=("value_usd", "sum"), net_weight_kg=("net_weight_kg", "sum"),
                 n_months=("month", "nunique"),
                 codes=("codes", lambda s: "+".join(sorted(set(s)))))
            .reset_index())
    mg = mg[mg["n_months"] == 12].assign(source="sum of 12 monthly records")
    a = a[~a["year"].isin(mg["year"])].assign(source="annual record")
    out = pd.concat([mg.drop(columns="n_months"), a.drop(columns=["period", "combined_code"])],
                    ignore_index=True)
    out["combined_code"] = out["codes"].str.contains("854140")
    out = out.merge(reported, on="year", how="left", validate="one_to_one")
    return out.sort_values("year").reset_index(drop=True)


def calibration(df: pd.DataFrame) -> pd.DataFrame:
    gw = pd.read_csv(CALIBRATION_FILE)
    world = annual_best(df, "CHN", "W00", "X")
    cal = gw.merge(world[["year", "value_usd", "net_weight_kg"]], on="year", how="left",
                   validate="one_to_one")
    cal["w_per_kg"] = cal["china_module_exports_gw"] * 1e9 / cal["net_weight_kg"]
    cal["usd_per_w"] = cal["value_usd"] / (cal["china_module_exports_gw"] * 1e9)
    return cal[["year", "china_module_exports_gw", "net_weight_kg", "value_usd", "w_per_kg", "usd_per_w"]]


def reconcile_annual(df: pd.DataFrame) -> pd.DataFrame:
    cn = annual_best(df, "CHN", "PAK", "X")
    pk = annual_best(df, "PAK", "CHN", "M")
    t = cn.merge(pk, on="year", how="outer", suffixes=("_cn", "_pk"), validate="one_to_one")
    t["pk_to_cn_value_ratio"] = t["value_usd_pk"] / t["value_usd_cn"]
    lo, hi = CIF_FOB_MARGIN
    t["value_gap_status"] = pd.cut(t["pk_to_cn_value_ratio"], [-float("inf"), 1 + lo, 1 + hi, float("inf")],
                                   labels=["Pakistan below China", "within freight margin",
                                           "Pakistan above China + freight"], right=False).astype(str)
    # value above what freight could explain (a lower bound on the unexplained excess)
    t["excess_value_usd"] = (t["value_usd_pk"] - t["value_usd_cn"] * (1 + hi)).clip(lower=0)
    t["shortfall_value_usd"] = (t["value_usd_cn"] * (1 + lo) - t["value_usd_pk"]).clip(lower=0)
    t["note"] = ""
    t.loc[~t["reported_by_country_cn"].astype(bool), "note"] += "China figure estimated by Comtrade (not reported); "
    t.loc[~t["reported_by_country_pk"].astype(bool), "note"] += "Pakistan figure estimated by Comtrade (not reported); "
    t.loc[t["combined_code_cn"] | t["combined_code_pk"], "note"] += "includes old combined PV+LED code; "
    t["note"] = t["note"].str.rstrip("; ").replace("", "none")
    cols = ["year", "value_usd_cn", "value_usd_pk", "pk_to_cn_value_ratio", "value_gap_status",
            "excess_value_usd", "shortfall_value_usd", "net_weight_kg_cn", "source_cn", "source_pk",
            "codes_cn", "codes_pk", "note"]
    return t[cols].sort_values("year").reset_index(drop=True)


def capacity_annual(df: pd.DataFrame) -> pd.DataFrame:
    cal = calibration(df)
    cn = annual_best(df, "CHN", "PAK", "X")
    pk = annual_best(df, "PAK", "CHN", "M")[["year", "value_usd"]].rename(columns={"value_usd": "value_usd_pk"})
    t = (cn[cn["year"] >= FIRST_ESTIMATE_YEAR]
         .merge(cal[["year", "w_per_kg", "usd_per_w"]], on="year", how="inner", validate="one_to_one")
         .merge(pk, on="year", how="left", validate="one_to_one"))
    t["gw_central"] = t["net_weight_kg"] * t["w_per_kg"] / 1e9
    t["gw_low"] = t["gw_central"] * (1 - SPECIFIC_POWER_BAND)
    t["gw_high"] = t["gw_central"] * (1 + SPECIFIC_POWER_BAND)
    t["gw_value_crosscheck"] = t["value_usd"] / t["usd_per_w"] / 1e9
    # price per watt implied by each side's value for the same estimated capacity
    t["cn_usd_per_w"] = t["value_usd"] / (t["gw_central"] * 1e9)
    t["pk_usd_per_w"] = t["value_usd_pk"] / (t["gw_central"] * 1e9)
    t["method_note"] = "China's reported module weight (HS 854143) x calibrated W/kg; " + t["source"]
    t["cumulative_gw_central"] = t["gw_central"].cumsum()
    t["cumulative_gw_low"] = t["gw_low"].cumsum()
    t["cumulative_gw_high"] = t["gw_high"].cumsum()
    return t[["year", "net_weight_kg", "w_per_kg", "gw_low", "gw_central", "gw_high", "gw_value_crosscheck",
              "cumulative_gw_low", "cumulative_gw_central", "cumulative_gw_high",
              "cn_usd_per_w", "pk_usd_per_w", "method_note"]]


def capacity_monthly(df: pd.DataFrame) -> pd.DataFrame:
    """Monthly GW from China's monthly export weights, using that year's calibration."""
    cal = calibration(df)[["year", "w_per_kg"]]
    cn = solar_series(df, "M", "CHN", "PAK", "X")
    pk = solar_series(df, "M", "PAK", "CHN", "M")[["period", "value_usd"]].rename(columns={"value_usd": "value_usd_pk"})
    t = (cn[cn["year"] >= FIRST_ESTIMATE_YEAR]
         .merge(cal, on="year", how="inner", validate="many_to_one")
         .merge(pk, on="period", how="left", validate="one_to_one"))
    t["gw_central"] = t["net_weight_kg"] * t["w_per_kg"] / 1e9
    t["gw_low"] = t["gw_central"] * (1 - SPECIFIC_POWER_BAND)
    t["gw_high"] = t["gw_central"] * (1 + SPECIFIC_POWER_BAND)
    return t[["period", "year", "month", "value_usd", "value_usd_pk", "net_weight_kg",
              "w_per_kg", "gw_low", "gw_central", "gw_high", "combined_code"]]


PUBLISHED_FILE = ROOT / "data" / "reference" / "published_estimates.csv"


def compare_published(cap_annual: pd.DataFrame, cap_monthly: pd.DataFrame) -> pd.DataFrame:
    """Compare our estimates with independently published figures.
    Pakistan's fiscal year runs July-June (FY2024 = July 2023 to June 2024)."""
    pub = pd.read_csv(PUBLISHED_FILE)
    m = cap_monthly.assign(fy=cap_monthly["year"] + (cap_monthly["month"] >= 7))
    fy = (m.groupby("fy").agg(n=("month", "count"), gw_low=("gw_low", "sum"),
                              gw_central=("gw_central", "sum"), gw_high=("gw_high", "sum"))
            .reset_index().query("n == 12").rename(columns={"fy": "period"})
            .assign(period_type="fiscal_year").drop(columns="n"))
    cy = (cap_annual[["year", "gw_low", "gw_central", "gw_high"]].rename(columns={"year": "period"})
          .assign(period_type="calendar_year"))
    ours = pd.concat([cy, fy], ignore_index=True)
    out = pub.merge(ours, on=["period_type", "period"], how="left", validate="many_to_one")
    out["within_range"] = (out["published_gw"] >= out["gw_low"]) & (out["published_gw"] <= out["gw_high"])
    return out


PLAUSIBLE_W_PER_KG = (15.0, 25.0)   # crystalline silicon modules (datasheets ~18-21, best ~24)
MAX_METHOD_DISAGREEMENT = 0.15      # weight- vs value-based GW


def check_estimates(cal: pd.DataFrame, cap: pd.DataFrame, published: pd.DataFrame | None = None) -> list:
    """Sanity checks on stage 2 outputs, reported alongside the data checks."""
    from .validate import Issue
    issues = []
    if published is not None:
        for _, r in published.iterrows():
            if pd.isna(r["gw_central"]):
                issues.append(Issue("published_comparison", "info",
                                    f"{r['period_type']} {r['period']}: no estimate to compare with {r['source']}"))
            elif not r["within_range"]:
                issues.append(Issue("published_comparison", "warning",
                                    f"{r['period_type']} {r['period']}: published {r['published_gw']} GW "
                                    f"({r['source']}) outside our range {r['gw_low']:.1f}-{r['gw_high']:.1f} GW"))
    lo, hi = PLAUSIBLE_W_PER_KG
    for _, r in cal[cal["year"] >= FIRST_ESTIMATE_YEAR].iterrows():
        if pd.isna(r["w_per_kg"]) or not lo <= r["w_per_kg"] <= hi:
            issues.append(Issue("calibration_plausible", "error",
                                f"{int(r['year'])}: calibrated {r['w_per_kg']:.1f} W/kg outside {lo}-{hi}"))
    for _, r in cap.iterrows():
        diff = r["gw_value_crosscheck"] / r["gw_central"] - 1
        if abs(diff) > MAX_METHOD_DISAGREEMENT:
            issues.append(Issue("methods_agree", "warning",
                                f"{int(r['year'])}: value-based estimate {r['gw_value_crosscheck']:.1f} GW differs "
                                f"from weight-based {r['gw_central']:.1f} GW by {diff:+.0%}"))
    return issues


def shipping_lag(df: pd.DataFrame, max_lag: int = 3, start: str = "202207") -> pd.DataFrame:
    """Correlation between China's monthly exports and Pakistan's imports k months later."""
    cn = solar_series(df, "M", "CHN", "PAK", "X").set_index("period")["value_usd"]
    pk = solar_series(df, "M", "PAK", "CHN", "M").set_index("period")["value_usd"]
    idx = pd.period_range(pd.Period(start, "M"), pd.Period(max(cn.index), "M"), freq="M").strftime("%Y%m")
    cn = cn.reindex(idx)
    pk_all = pk.copy()
    rows = []
    for k in range(max_lag + 1):
        later = [(pd.Period(p, "M") + k).strftime("%Y%m") for p in idx]
        pair = pd.DataFrame({"cn": cn.values, "pk": pk_all.reindex(later).values}).dropna()
        rows.append({"lag_months": k, "n_months": len(pair),
                     "correlation": pair["cn"].corr(pair["pk"]) if len(pair) > 2 else float("nan")})
    return pd.DataFrame(rows)
