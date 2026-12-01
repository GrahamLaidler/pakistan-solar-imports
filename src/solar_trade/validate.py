"""Data checks. Each check returns a list of Issue records.

Severity:
  error   - the dataset should not be published until fixed
  warning - publishable, but users should know (documented in the method notes)
  info    - a known feature of the source data, recorded for transparency
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import pandas as pd

from .clean import KEY_COLS

HS2022_SPLIT = {"854141", "854142", "854143", "854149"}
MAIN_CODES = {"854140", "854143"}  # the series the analysis relies on


@dataclass
class Issue:
    check: str
    severity: str
    message: str


def _series_id(df: pd.DataFrame) -> pd.Series:
    return df["reporter"] + "->" + df["partner"] + " " + df["flow"] + " " + df["hs_code"]


def check_unique_keys(df: pd.DataFrame) -> list[Issue]:
    dup = df[df.duplicated(KEY_COLS, keep=False)]
    if dup.empty:
        return []
    return [Issue("unique_keys", "error",
                  f"{len(dup)} rows share a key {KEY_COLS}, e.g. "
                  f"{dup.iloc[0][KEY_COLS].to_dict()}")]


def check_values(df: pd.DataFrame) -> list[Issue]:
    issues = []
    neg = df[(df["value_usd"] < 0) | (df["net_weight_kg"].fillna(0) < 0)]
    if not neg.empty:
        issues.append(Issue("values", "error", f"{len(neg)} rows with negative value or weight"))
    missing = df[df["value_usd"].isna()]
    if not missing.empty:
        issues.append(Issue("values", "error", f"{len(missing)} rows with missing value"))
    return issues


def check_hs_versions(df: pd.DataFrame) -> list[Issue]:
    """854140 should only appear before 2022; the split codes only from 2022."""
    issues = []
    old_late = df[(df["hs_code"] == "854140") & (df["year"] >= 2022)]
    new_early = df[df["hs_code"].isin(HS2022_SPLIT) & (df["year"] < 2022)]
    if not old_late.empty:
        for (rep, freq), g in old_late.groupby(["reporter", "freq"]):
            issues.append(Issue("hs_versions", "warning",
                                f"{rep} ({freq}) still used combined code 854140 in periods "
                                f"{sorted(g['period'].unique())}: series break; PV and LEDs not separable there"))
    if not new_early.empty:
        issues.append(Issue("hs_versions", "warning",
                            f"HS 2022 split codes reported before 2022: "
                            f"{sorted(int(y) for y in new_early['year'].unique())}"))
    return issues


def check_monthly_completeness(df: pd.DataFrame, last_complete_year: int) -> list[Issue]:
    """Every complete year with annual data should have 12 monthly records per series.

    Gaps are a warning for the main solar series. For minor codes, Comtrade omits months
    with no trade, so gaps are recorded as info. Gaps in HS 2022 codes that the reporter
    filled with the old combined code (mid-year switch) are also info.
    """
    issues = []
    m = df[df["freq"] == "M"]
    a = df[(df["freq"] == "A") & (df["year"] <= last_complete_year)]
    for (sid, year), g in a.groupby([_series_id(a), "year"]):
        code = g["hs_code"].iloc[0]
        months = set(m[(_series_id(m) == sid) & (m["year"] == year)]["month"].dropna().astype(int))
        missing = sorted(set(range(1, 13)) - months)
        if not missing:
            continue
        year = int(year)
        if len(missing) == 12:
            issues.append(Issue("monthly_completeness", "info",
                                f"{sid} {year}: annual data only, no monthly records"))
            continue
        old_sid = sid.replace(code, "854140")
        old_months = set(m[(_series_id(m) == old_sid) & (m["year"] == year)]["month"].dropna().astype(int))
        if code in HS2022_SPLIT and set(missing) <= old_months:
            issues.append(Issue("monthly_completeness", "info",
                                f"{sid} {year}: months {missing} reported under old combined code 854140"))
        elif code in MAIN_CODES:
            issues.append(Issue("monthly_completeness", "warning",
                                f"{sid} {year}: months missing {missing}"))
        else:
            issues.append(Issue("monthly_completeness", "info",
                                f"{sid} {year}: minor code, months absent (probably no trade) {missing}"))
    return issues


def check_monthly_vs_annual(df: pd.DataFrame, tolerance: float = 0.02) -> list[Issue]:
    """Sum of 12 months should match the annual figure (Comtrade revises them separately)."""
    issues = []
    m = df[df["freq"] == "M"].assign(sid=lambda d: _series_id(d))
    a = df[df["freq"] == "A"].assign(sid=lambda d: _series_id(d))
    msum = (m.groupby(["sid", "year"])
             .agg(value_m=("value_usd", "sum"), n=("month", "nunique")).reset_index())
    msum = msum[msum["n"] == 12]
    comp = msum.merge(a[["sid", "year", "value_usd"]], on=["sid", "year"], how="inner",
                      validate="one_to_one")
    comp["rel_diff"] = (comp["value_m"] - comp["value_usd"]) / comp["value_usd"]
    for _, r in comp[comp["rel_diff"].abs() > tolerance].iterrows():
        issues.append(Issue("monthly_vs_annual", "warning",
                            f"{r['sid']} {r['year']}: months sum to {r['value_m']/1e6:,.1f}m USD vs "
                            f"annual {r['value_usd']/1e6:,.1f}m ({r['rel_diff']:+.1%})"))
    return issues


def check_bilateral_within_world(df: pd.DataFrame) -> list[Issue]:
    """A country's trade with one partner cannot exceed its trade with the world."""
    issues = []
    keys = ["freq", "period", "reporter", "flow", "hs_code"]
    bil = df[df["partner"] != "W00"]
    world = df[df["partner"] == "W00"]
    comp = bil.merge(world[keys + ["value_usd"]], on=keys, suffixes=("", "_world"),
                     how="inner", validate="many_to_one")
    over = comp[comp["value_usd"] > comp["value_usd_world"] * 1.0001]
    for _, r in over.iterrows():
        issues.append(Issue("bilateral_within_world", "error",
                            f"{r['reporter']}->{r['partner']} {r['period']} {r['hs_code']} exceeds world total"))
    return issues


def check_derived_weights(df: pd.DataFrame, max_distinct_share: float = 0.34) -> list[Issue]:
    """Flag series whose 'estimated' weights are value multiplied by a few fixed ratios
    (a step pattern): those weights carry no independent information about volume."""
    issues = []
    m = df[(df["freq"] == "M") & df["net_weight_kg"].notna() & (df["value_usd"] > 0)].copy()
    m["kg_per_usd"] = (m["net_weight_kg"] / m["value_usd"]).round(5)
    m["sid"] = _series_id(m)
    for (sid, year), g in m.groupby(["sid", "year"]):
        if len(g) < 3 or not g["net_weight_estimated"].all():
            continue
        ratios = sorted(g["kg_per_usd"].unique())
        if len(ratios) <= max(1, int(len(g) * max_distinct_share)):
            issues.append(Issue("derived_weights", "warning",
                                f"{sid} {int(year)}: all {len(g)} monthly weights are value x one of "
                                f"{len(ratios)} fixed ratios ({', '.join(f'{r:.4f}' for r in ratios)} kg/USD); "
                                f"not usable as a volume measure"))
    return issues


def check_unit_value_outliers(df: pd.DataFrame, factor: float = 5.0) -> list[Issue]:
    """Monthly value per item far from the series median usually means a quantity error.
    Only PV modules: item counts under the old combined code mix panels with tiny LEDs,
    so they are meaningless by construction."""
    issues = []
    m = df[(df["freq"] == "M") & (df["qty_unit"] == "u") & (df["qty"] > 0)
           & (df["hs_code"] == "854143")].copy()
    m["usd_per_item"] = m["value_usd"] / m["qty"]
    m["sid"] = _series_id(m)
    for sid, g in m.groupby("sid"):
        med = g["usd_per_item"].median()
        bad = g[(g["usd_per_item"] > med * factor) | (g["usd_per_item"] < med / factor)]
        for _, r in bad.iterrows():
            issues.append(Issue("unit_value_outliers", "warning",
                                f"{sid} {r['period']}: {r['usd_per_item']:,.2f} USD per item vs series "
                                f"median {med:,.2f} (quantity {r['qty']:,.0f} items looks wrong)"))
    return issues


def check_recent_months_low(df: pd.DataFrame, n_recent: int = 6, factor: float = 0.25) -> list[Issue]:
    """The latest months of a series far below the year before usually mean late or
    incomplete reporting rather than a real collapse in trade. Only PV modules (854143)."""
    issues = []
    m = df[(df["freq"] == "M") & (df["hs_code"] == "854143")].assign(sid=lambda d: _series_id(d))
    for sid, g in m.groupby("sid"):
        g = g.sort_values("period")
        if len(g) < n_recent + 12:
            continue
        recent, before = g.iloc[-n_recent:], g.iloc[-(n_recent + 12):-n_recent]
        base = before["value_usd"].median()
        low = recent[recent["value_usd"] < base * factor]
        if not low.empty:
            issues.append(Issue("recent_months_low", "warning",
                                f"{sid}: months {list(low['period'])} below {factor:.0%} of the median of the "
                                f"previous 12 months ({base/1e6:,.1f}m USD); possibly incomplete or not yet revised"))
    return issues


# UN Comtrade's re-dissemination policy lets free services offer up to 100,000 original
# records (https://uncomtrade.org/docs/re-dissemination-of-data/). solar_trade_long.csv
# republishes original records, so publication stops before it reaches that limit.
REDISSEMINATION_LIMIT = 100_000
REDISSEMINATION_WARN_SHARE = 0.9


def check_record_limit(df: pd.DataFrame, limit: int = REDISSEMINATION_LIMIT,
                       warn_share: float = REDISSEMINATION_WARN_SHARE) -> list[Issue]:
    n = len(df)
    if n >= limit:
        return [Issue("record_limit", "error",
                      f"{n:,} original UN Comtrade records would be republished; UN Comtrade's "
                      f"re-dissemination policy allows free services up to {limit:,}")]
    if n >= limit * warn_share:
        return [Issue("record_limit", "warning",
                      f"{n:,} original UN Comtrade records republished, approaching the "
                      f"{limit:,} allowed for free services")]
    return []


def run_all(df: pd.DataFrame, last_complete_year: int) -> list[Issue]:
    issues: list[Issue] = []
    issues += check_record_limit(df)
    issues += check_unique_keys(df)
    issues += check_values(df)
    issues += check_hs_versions(df)
    issues += check_monthly_completeness(df, last_complete_year)
    issues += check_monthly_vs_annual(df)
    issues += check_bilateral_within_world(df)
    issues += check_derived_weights(df)
    issues += check_unit_value_outliers(df)
    issues += check_recent_months_low(df)
    return issues


def to_markdown(issues: list[Issue]) -> str:
    if not issues:
        return "All checks passed.\n"
    order = {"error": 0, "warning": 1, "info": 2}
    lines = ["| Severity | Check | Detail |", "|---|---|---|"]
    for i in sorted(issues, key=lambda i: (order[i.severity], i.check, i.message)):
        lines.append(f"| {i.severity} | {i.check} | {i.message} |")
    return "\n".join(lines) + "\n"


def as_records(issues: list[Issue]) -> list[dict]:
    return [asdict(i) for i in issues]
