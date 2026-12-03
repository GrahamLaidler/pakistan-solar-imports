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

Cross-check: a value-based estimate divides China->Pakistan export value by China's average
export price per watt (world value / world GW). It is not independent: InfoLink's GW cancels
out, so the two estimates differ only by the ratio of Pakistan's US$/kg to the world's.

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
SHIPPING_LAG_MONTHS = 1          # Pakistan's imports in month m+1 match China's exports in month m


def _sum_or_na(s: pd.Series) -> float:
    """Sum that stays missing when every value is missing (pandas would give 0)."""
    return s.sum(min_count=1)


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
                    .agg(value_usd=("value_usd", "sum"), net_weight_kg=("net_weight_kg", _sum_or_na),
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
            .agg(value_usd=("value_usd", "sum"), net_weight_kg=("net_weight_kg", _sum_or_na),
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


def lagged_comparison(df: pd.DataFrame, lag_months: int = SHIPPING_LAG_MONTHS) -> pd.DataFrame:
    """Like-for-like comparison of the two sides for each of China's export years.

    China's exports in month m are matched with Pakistan's imports in month m + lag, and
    only under the same product code on both sides (so Pakistan's months under the old
    combined code are not compared with China's modules-only code). Where China has only
    an annual record, it is compared with Pakistan's imports over the 12 months shifted by
    the lag, if all of them are available under the same code.

    Columns: year, cn_value_compared, pk_value_compared, months_compared, comparison_basis.
    """
    codes = ["854140", "854143"]
    sel = lambda rep, par, flow, freq: df[(df["freq"] == freq) & (df["reporter"] == rep)
                                          & (df["partner"] == par) & (df["flow"] == flow)
                                          & df["hs_code"].isin(codes)]
    cn_m = sel("CHN", "PAK", "X", "M").set_index(["period", "hs_code"])["value_usd"]
    pk_m = sel("PAK", "CHN", "M", "M").set_index(["period", "hs_code"])["value_usd"]
    cn_a = sel("CHN", "PAK", "X", "A").assign(year=lambda d: d["year"].astype(int)).set_index(["year", "hs_code"])["value_usd"]
    cn_periods = set(cn_m.index.get_level_values(0))
    years = sorted(set(cn_a.index.get_level_values(0)) | {int(p[:4]) for p in cn_periods})
    rows = []
    for year in years:
        months = pd.period_range(f"{year}-01", periods=12, freq="M")
        later = {p: (p + lag_months).strftime("%Y%m") for p in months}
        cn_val = pk_val = 0.0
        paired = set()
        if any(p.strftime("%Y%m") in cn_periods for p in months):
            for p in months:
                for c in codes:
                    if (p.strftime("%Y%m"), c) in cn_m.index and (later[p], c) in pk_m.index:
                        cn_val += cn_m[(p.strftime("%Y%m"), c)]
                        pk_val += pk_m[(later[p], c)]
                        paired.add(p)
            basis = (f"China's monthly exports vs Pakistan's imports {lag_months} month(s) later, same code; "
                     f"{len(paired)} of 12 months comparable")
        else:
            basis = "not comparable: Pakistan's shifted months incomplete or under a different code"
            for c in codes:
                if (year, c) in cn_a.index and all((later[p], c) in pk_m.index for p in months):
                    cn_val, pk_val = cn_a[(year, c)], sum(pk_m[(later[p], c)] for p in months)
                    paired = set(months)
                    first, last = months[0] + lag_months, months[-1] + lag_months
                    basis = (f"China's annual record vs Pakistan's imports {first.strftime('%b %Y')}–"
                             f"{last.strftime('%b %Y')}, same code")
                    break
        rows.append({"year": year, "cn_value_compared": cn_val if paired else float("nan"),
                     "pk_value_compared": pk_val if paired else float("nan"),
                     "months_compared": len(paired), "comparison_basis": basis})
    return pd.DataFrame(rows)


def reconcile_annual(df: pd.DataFrame) -> pd.DataFrame:
    """Each side's recorded calendar-year value, plus a like-for-like comparison that
    allows for the shipping lag and product-code differences (see lagged_comparison).
    The ratio, status, excess and shortfall use the like-for-like comparison."""
    cn = annual_best(df, "CHN", "PAK", "X")
    pk = annual_best(df, "PAK", "CHN", "M")
    t = cn.merge(pk, on="year", how="outer", suffixes=("_cn", "_pk"), validate="one_to_one")
    t["calendar_year_ratio"] = t["value_usd_pk"] / t["value_usd_cn"]
    t = t.merge(lagged_comparison(df), on="year", how="left", validate="one_to_one")
    t["pk_to_cn_value_ratio"] = t["pk_value_compared"] / t["cn_value_compared"]
    lo, hi = CIF_FOB_MARGIN
    t["value_gap_status"] = pd.cut(t["pk_to_cn_value_ratio"], [-float("inf"), 1 + lo, 1 + hi, float("inf")],
                                   labels=["Pakistan below China", "within freight margin",
                                           "Pakistan above China + freight"], right=False).astype(str)
    # value above what freight could explain (a lower bound on the unexplained excess)
    t["excess_value_usd"] = (t["pk_value_compared"] - t["cn_value_compared"] * (1 + hi)).clip(lower=0)
    t["shortfall_value_usd"] = (t["cn_value_compared"] * (1 + lo) - t["pk_value_compared"]).clip(lower=0)
    t.loc[t["pk_to_cn_value_ratio"].isna(), "value_gap_status"] = "not comparable"
    t["note"] = ""
    t.loc[t["months_compared"].between(1, 11), "note"] += "only part of the year comparable; "
    t.loc[~t["reported_by_country_cn"].astype(bool), "note"] += "China figure estimated by Comtrade (not reported); "
    t.loc[~t["reported_by_country_pk"].astype(bool), "note"] += "Pakistan figure estimated by Comtrade (not reported); "
    t.loc[t["combined_code_cn"] | t["combined_code_pk"], "note"] += "includes old combined PV+LED code; "
    t["note"] = t["note"].str.rstrip("; ").replace("", "none")
    cols = ["year", "value_usd_cn", "value_usd_pk", "calendar_year_ratio",
            "cn_value_compared", "pk_value_compared", "months_compared", "comparison_basis",
            "pk_to_cn_value_ratio", "value_gap_status", "excess_value_usd", "shortfall_value_usd",
            "net_weight_kg_cn", "source_cn", "source_pk", "codes_cn", "codes_pk", "note"]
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
INSTALLED_FILE = ROOT / "data" / "reference" / "installed_capacity_estimates.csv"


SPLIT_METHODS = ("imports", "china_monthly")   # first is used; second is a check
MAX_SPLIT_DISAGREEMENT = 0.05  # cumulative shipments under the two splits
EMBER_MONTHLY_FILE = ROOT / "data" / "reference" / "ember_pakistan_panels_monthly.csv"


def ember_monthly() -> pd.DataFrame:
    """China's monthly panel exports to Pakistan from Chinese customs, via Ember
    (see ember.py). Empty if the reference file is missing."""
    if not EMBER_MONTHLY_FILE.exists():
        return pd.DataFrame(columns=["period", "year", "month", "weight_kg", "ember_gw"])
    return pd.read_csv(EMBER_MONTHLY_FILE, dtype={"period": str})


def monthly_shipments_filled(df: pd.DataFrame, lag_months: int = SHIPPING_LAG_MONTHS,
                             split: str = "imports") -> pd.DataFrame:
    """Monthly GW shipped from China. Where UN Comtrade has China's annual total for a year
    but not all 12 monthly records (2025 at the time of writing), the months that are
    missing are filled by splitting what the annual total leaves after the reported months.
    Once all 12 months are published, they are used as they are and nothing is split.

    split="imports" (used for the estimates): in proportion to Pakistan's monthly import
    values in UN Comtrade, shifted by the shipping lag (Pakistan's imports in month m+lag
    correspond to China's exports in month m).
    split="china_monthly" (a check only): in proportion to China's own monthly export
    weights from Chinese customs, as published by Ember. Falls back to Pakistan's imports
    if those months are not available.

    If the reported months already exceed the annual total, the missing months are set to
    zero and `remainder_negative` is True (check_split reports it).

    Columns: period, year, month, gw_central, gw_low, gw_high, source, remainder_negative, split.
    """
    if split not in SPLIT_METHODS:
        raise ValueError(f"split must be one of {SPLIT_METHODS}")
    china_m = ember_monthly().set_index("period")["weight_kg"]
    m = capacity_monthly(df)[["period", "year", "month", "gw_central", "gw_low", "gw_high"]].assign(
        source="China monthly record", remainder_negative=False)
    annual = capacity_annual(df)
    pk = solar_series(df, "M", "PAK", "CHN", "M").set_index("period")["value_usd"]
    filled = [m]
    bands = ("gw_central", "gw_low", "gw_high")
    for _, a in annual.iterrows():
        year = int(a["year"])
        reported = m[m["year"] == year]
        have = set(reported["month"].dropna().astype(int))
        if len(have) == 12:
            continue
        months = [p for p in pd.period_range(f"{year}-01", periods=12, freq="M") if p.month not in have]
        rest = {b: a[b] - reported[b].sum() for b in bands}
        negative = bool(rest["gw_central"] < 0)
        if negative:
            rest = {b: 0.0 for b in bands}
        weights = pd.Series([china_m.get(p.strftime("%Y%m")) for p in months], dtype="float64")
        source = "China annual total split by China's monthly export weights (Chinese customs, via Ember)"
        if split == "imports" or weights.isna().any() or weights.sum() <= 0:
            weights = pd.Series([pk.get((p + lag_months).strftime("%Y%m")) for p in months], dtype="float64")
            source = f"China annual total split by Pakistan's monthly imports ({lag_months}-month lag)"
        if weights.isna().any():
            weights = pd.Series([pk.get(p.strftime("%Y%m")) for p in months], dtype="float64")
            source = "China annual total split by Pakistan's monthly imports (no lag)"
        if weights.isna().any() or weights.sum() <= 0:
            weights = pd.Series([1.0] * len(months))
            source = "China annual total split evenly across months"
        if have:
            source = source.replace("China annual total",
                                    f"Rest of China annual total after {len(have)} monthly records")
        share = weights / weights.sum()
        filled.append(pd.DataFrame({
            "period": [p.strftime("%Y%m") for p in months], "year": year, "month": [p.month for p in months],
            **{b: share.values * rest[b] for b in bands}, "source": source, "remainder_negative": negative}))
    out = pd.concat(filled, ignore_index=True).sort_values("period").reset_index(drop=True)
    if out["period"].duplicated().any():
        raise ValueError("duplicate months after filling")
    return out.assign(split=split)


def compare_installed(df: pd.DataFrame) -> pd.DataFrame:
    """Compare installed-capacity estimates with our cumulative shipments up to each
    estimate's date. Shipments since January 2022 only; earlier shipments are not
    estimated (see method notes), so cumulative shipments are a lower bound on all
    panels ever shipped.

    Where the date falls inside a year UN Comtrade has only annually, the annual total is
    split across months by Pakistan's lagged imports (UN Comtrade). The same total split
    by China's own monthly customs figures (Ember) is recorded as a check. The gap range
    compares the shipment range with the installed estimate's own range.

    For context, panels shipped before 2022 are taken from Ember's estimate (value / price,
    Chinese customs code 85414020), which UN Comtrade's codes can't separate from LEDs."""
    inst = pd.read_csv(INSTALLED_FILE)
    ships = {s: monthly_shipments_filled(df, split=s) for s in SPLIT_METHODS}
    rows = []
    for _, r in inst.iterrows():
        upto = str(r["as_of"]).replace("-", "")
        row = r.to_dict()
        for name, ship in ships.items():
            s = ship[ship["period"] <= upto]
            complete = (not s.empty) and s["period"].max() == upto
            for b in ("low", "central", "high"):
                row[f"shipped_gw_{b}_{name}_split"] = s[f"gw_{b}"].sum() if complete else float("nan")
            row["months_allocated_from_annual"] = int((s["source"] != "China monthly record").sum()) if complete else 0
        rows.append(row)
    out = pd.DataFrame(rows)
    for b in ("low", "central", "high"):
        out[f"shipped_since_2022_gw_{b}"] = out[f"shipped_gw_{b}_{SPLIT_METHODS[0]}_split"]
    out["split_check_difference"] = (out["shipped_gw_central_china_monthly_split"]
                                     / out["shipped_since_2022_gw_central"] - 1)
    em = ember_monthly()
    pre = em.loc[em["year"] < 2022, "ember_gw"].sum() if not em.empty else float("nan")
    out["shipped_before_2022_gw_ember"] = pre
    inst_lo = out["gw_low"].fillna(out["gw_central"])
    inst_hi = out["gw_high"].fillna(out["gw_central"])
    out["gap_gw_low"] = out["shipped_since_2022_gw_low"] - inst_hi
    out["gap_gw_central"] = out["shipped_since_2022_gw_central"] - out["gw_central"]
    out["gap_gw_high"] = out["shipped_since_2022_gw_high"] - inst_lo
    out["installed_share_of_shipments"] = out["gw_central"] / out["shipped_since_2022_gw_central"]
    return out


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


MIN_CHINA_SHARE = 0.98             # the estimates cover only panels from China


def china_share_of_imports(df: pd.DataFrame) -> pd.DataFrame:
    """China's share of Pakistan's recorded solar panel imports by value, each year from 2022
    (Pakistan's own records; annual totals from monthly records where complete)."""
    from .config import REEXPORT_FIRST_YEAR
    cn = annual_best(df, "PAK", "CHN", "M")[["year", "value_usd"]].rename(columns={"value_usd": "imports_from_china_usd"})
    w = annual_best(df, "PAK", "W00", "M")[["year", "value_usd"]].rename(columns={"value_usd": "imports_from_world_usd"})
    out = w.merge(cn, on="year", how="left", validate="one_to_one")
    out = out[out["year"] >= REEXPORT_FIRST_YEAR].reset_index(drop=True)
    out["china_share"] = out["imports_from_china_usd"] / out["imports_from_world_usd"]
    return out


REEXPORT_MAX_SHARE = 0.02          # recorded re-exports above 2% of imports would change the estimates


def reexports_annual(rx: pd.DataFrame, df: pd.DataFrame) -> pd.DataFrame:
    """Pakistan's recorded exports and re-exports of solar panels to all countries,
    compared with China's exports to Pakistan.

    rx: tidy annual records from the re-export queries; df: the main tidy table.
    A missing value means the country reported nothing for that flow and year."""
    from .config import REEXPORT_FIRST_YEAR
    cn = annual_best(df, "CHN", "PAK", "X")[["year", "value_usd"]].rename(columns={"value_usd": "china_exports_to_pakistan_usd"})
    years = cn[cn["year"] >= REEXPORT_FIRST_YEAR]["year"].astype(int)
    x = rx[(rx["freq"] == "A") & rx["hs_code"].isin(["854140", "854143"])]
    def total(reporter, partner, flow):
        s = x[(x["reporter"] == reporter) & (x["partner"] == partner) & (x["flow"] == flow)]
        return s.groupby(s["year"].astype(int))["value_usd"].sum().rename(f"{reporter}_{flow}_{partner}")
    out = pd.DataFrame({"year": years}).merge(cn, on="year", how="left", validate="one_to_one")
    cols = {"pakistan_exports_to_world_usd": total("PAK", "W00", "X"),
            "pakistan_reexports_to_world_usd": total("PAK", "W00", "RX")}
    for name, s in cols.items():
        out = out.merge(s.rename(name), left_on="year", right_index=True, how="left", validate="one_to_one")
    out["reexport_share_of_imports"] = (out[["pakistan_exports_to_world_usd", "pakistan_reexports_to_world_usd"]]
                                        .sum(axis=1, min_count=1).fillna(0)
                                        / out["china_exports_to_pakistan_usd"])
    return out


PLAUSIBLE_W_PER_KG = (15.0, 25.0)   # crystalline silicon modules (datasheets ~18-21, best ~24)
MAX_METHOD_DISAGREEMENT = 0.15      # weight- vs value-based GW


def check_estimates(cal: pd.DataFrame, cap: pd.DataFrame, published: pd.DataFrame | None = None,
                    installed: pd.DataFrame | None = None, reexports: pd.DataFrame | None = None,
                    china_share: pd.DataFrame | None = None) -> list:
    """Sanity checks on stage 2 outputs, reported alongside the data checks."""
    from .validate import Issue
    issues = []
    if china_share is not None:
        for _, r in china_share.iterrows():
            if pd.isna(r["china_share"]) or r["china_share"] < MIN_CHINA_SHARE:
                issues.append(Issue("china_share", "warning",
                                    f"{int(r['year'])}: China supplied {r['china_share']:.1%} of Pakistan's recorded "
                                    f"solar panel imports (below {MIN_CHINA_SHARE:.0%}); imports from elsewhere "
                                    f"are not in the estimates"))
    if reexports is not None:
        for _, r in reexports.iterrows():
            if r["reexport_share_of_imports"] > REEXPORT_MAX_SHARE:
                issues.append(Issue("reexports", "warning",
                                    f"{int(r['year'])}: Pakistan's recorded solar exports are "
                                    f"{r['reexport_share_of_imports']:.1%} of China's exports to Pakistan; "
                                    f"consider subtracting them from the shipment estimates"))
    if installed is not None:
        for _, r in installed.iterrows():
            if pd.isna(r["shipped_since_2022_gw_central"]):
                issues.append(Issue("installed_comparison", "info",
                                    f"{r['source']} ({r['as_of']}): no shipment estimate covers that date"))
            elif r["uses_trade_data"] == "no" and r["gw_central"] > r["shipped_since_2022_gw_high"]:
                issues.append(Issue("installed_comparison", "warning",
                                    f"{r['source']} ({r['as_of']}): installed {r['gw_central']} GW exceeds "
                                    f"panels shipped since 2022 ({r['shipped_since_2022_gw_high']:.1f} GW at most)"))
            if (r["months_allocated_from_annual"] > 0 and pd.notna(r["split_check_difference"])
                    and abs(r["split_check_difference"]) > MAX_SPLIT_DISAGREEMENT):
                issues.append(Issue("split_check", "warning",
                                    f"{r['source']} ({r['as_of']}): shipments split by China's own monthly customs "
                                    f"figures differ by {r['split_check_difference']:+.1%} from the split by "
                                    f"Pakistan's imports"))
            if pd.isna(r["shipped_since_2022_gw_central"]):
                pass
            elif r["uses_trade_data"] == "no" and r["gap_gw_low"] > 0:
                issues.append(Issue("installed_comparison", "info",
                                    f"{r['source']} ({r['as_of']}): panels shipped since 2022 exceed this "
                                    f"installed estimate by {r['gap_gw_low']:.1f}-{r['gap_gw_high']:.1f} GW"))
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


def check_split(filled: pd.DataFrame) -> list:
    """Report which years' monthly estimates are split from China's annual total
    (info), and warn where China's reported months already exceed its annual total."""
    from .validate import Issue
    issues = []
    f = filled[filled["source"] != "China monthly record"]
    for year, g in f.groupby("year"):
        n = len(g)
        what = ("UN Comtrade has no monthly records from China" if n == 12
                else f"UN Comtrade has China's monthly records for {12 - n} months")
        issues.append(Issue("monthly_split", "info",
                            f"{int(year)}: {what}; {n} months split from China's annual total ({g['source'].iloc[0]})"))
        if g["remainder_negative"].any():
            issues.append(Issue("monthly_split", "warning",
                                f"{int(year)}: China's {12 - n} monthly records exceed its annual total; "
                                f"the other {n} months are set to zero"))
    return issues


def shipping_lag(df: pd.DataFrame, max_lag: int = 3, start: str = "202207") -> pd.DataFrame:
    """Correlation between China's monthly exports and Pakistan's imports k months later,
    on levels and on month-to-month changes (changes remove the shared trend, so they
    test the timing more strictly)."""
    cn = solar_series(df, "M", "CHN", "PAK", "X").set_index("period")["value_usd"]
    pk = solar_series(df, "M", "PAK", "CHN", "M").set_index("period")["value_usd"]
    idx = pd.period_range(pd.Period(start, "M"), pd.Period(max(cn.index), "M"), freq="M").strftime("%Y%m")
    cn = cn.reindex(idx)
    pk_all = pk.copy()
    rows = []
    for k in range(max_lag + 1):
        later = [(pd.Period(p, "M") + k).strftime("%Y%m") for p in idx]
        both = pd.DataFrame({"cn": cn.values, "pk": pk_all.reindex(later).values})
        pair = both.dropna()
        changes = both.diff().dropna()
        rows.append({"lag_months": k, "n_months": len(pair),
                     "correlation": pair["cn"].corr(pair["pk"]) if len(pair) > 2 else float("nan"),
                     "correlation_of_changes": changes["cn"].corr(changes["pk"]) if len(changes) > 2 else float("nan")})
    # Rounded so that floating-point differences between machines don't show up as data changes
    return pd.DataFrame(rows).round({"correlation": 6, "correlation_of_changes": 6})
