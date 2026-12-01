"""Stage 2 tests: known inputs give known outputs, and sanity checks fail on bad inputs."""
import pandas as pd
import pytest

from solar_trade import estimate
from solar_trade.clean import tidy
from test_validate import rec

CN = ("CHN", 156)
PK = ("PAK", 586)
W = ("W00", 0)


def series(year, reporter, partner, flow, monthly_value, monthly_weight=None, code="854143", months=range(1, 13)):
    return [rec(f"{year}{m:02d}", monthly_value, weight=monthly_weight, reporter=reporter, partner=partner,
                flow=flow, code=code) for m in months]


def test_annual_best_sums_months_across_a_code_switch():
    # Pakistan files Jan-Jun under the old code and Jul-Dec under the new one;
    # its annual record only has the new code.
    recs = (series(2022, PK, CN, "M", 10.0, code="854140", months=range(1, 7))
            + series(2022, PK, CN, "M", 10.0, code="854143", months=range(7, 13))
            + [rec("2022", 60.0, reporter=PK, partner=CN, flow="M", code="854143")])
    best = estimate.annual_best(tidy(recs), "PAK", "CHN", "M")
    row = best.iloc[0]
    assert row["value_usd"] == pytest.approx(120.0)
    assert row["source"] == "sum of 12 monthly records"
    assert row["combined_code"]


def test_annual_best_falls_back_to_annual_record():
    recs = (series(2025, CN, PK, "X", 10.0, months=range(1, 4))     # incomplete months
            + [rec("2025", 500.0, reporter=CN, partner=PK, flow="X")])
    best = estimate.annual_best(tidy(recs), "CHN", "PAK", "X")
    assert best.iloc[0]["value_usd"] == 500.0
    assert best.iloc[0]["source"] == "annual record"


def test_capacity_uses_calibrated_specific_power(monkeypatch, tmp_path):
    # China->world: 1,000 t for 20 GW => 20 W/kg; China->Pakistan: 100 t => 2 GW
    cal_file = tmp_path / "gw.csv"
    pd.DataFrame({"year": [2024], "china_module_exports_gw": [20.0]}).to_csv(cal_file, index=False)
    monkeypatch.setattr(estimate, "CALIBRATION_FILE", cal_file)
    recs = (series(2024, CN, W, "X", 1e9 / 12, monthly_weight=1e9 / 12)
            + series(2024, CN, PK, "X", 1e8 / 12, monthly_weight=1e8 / 12)
            + series(2024, PK, CN, "M", 1.2e8 / 12))
    cap = estimate.capacity_annual(tidy(recs)).iloc[0]
    assert cap["w_per_kg"] == pytest.approx(20.0)
    assert cap["gw_central"] == pytest.approx(2.0)
    assert (cap["gw_low"], cap["gw_high"]) == pytest.approx((1.8, 2.2))
    assert cap["gw_value_crosscheck"] == pytest.approx(2.0)
    assert cap["pk_usd_per_w"] / cap["cn_usd_per_w"] == pytest.approx(1.2)


def test_check_estimates_flags_implausible_calibration_and_disagreement():
    cal = pd.DataFrame({"year": [2024], "w_per_kg": [40.0]})
    cap = pd.DataFrame({"year": [2024], "gw_central": [10.0], "gw_value_crosscheck": [14.0]})
    checks = {i.check: i.severity for i in estimate.check_estimates(cal, cap)}
    assert checks == {"calibration_plausible": "error", "methods_agree": "warning"}
    good_cal = pd.DataFrame({"year": [2024], "w_per_kg": [19.0]})
    good_cap = pd.DataFrame({"year": [2024], "gw_central": [10.0], "gw_value_crosscheck": [10.5]})
    assert estimate.check_estimates(good_cal, good_cap) == []


def _two_year_records(monthly_2025=False):
    """2024 with China monthly; 2025 with only China's annual total. Pakistan's imports
    in 2025 are concentrated in March (so China's February share is largest with a 1-month lag)."""
    recs = (series(2024, CN, W, "X", 1e9 / 12, monthly_weight=1e9 / 12)
            + series(2025, CN, W, "X", 1e9 / 12, monthly_weight=1e9 / 12)
            + series(2024, CN, PK, "X", 1e8 / 12, monthly_weight=1e8 / 12)
            + [rec("2025", 1.2e8, weight=1.2e8, reporter=CN, partner=PK, flow="X")]
            + series(2024, PK, CN, "M", 1e8 / 12))
    pk25 = [10.0] * 12
    pk25[2] = 120.0  # March 2025
    recs += [rec(f"2025{m:02d}", v, reporter=PK, partner=CN, flow="M") for m, v in zip(range(1, 13), pk25)]
    recs += [rec("202601", 10.0, reporter=PK, partner=CN, flow="M")]
    return recs


def test_annual_total_is_split_by_lagged_import_shares(monkeypatch, tmp_path):
    cal_file = tmp_path / "gw.csv"
    pd.DataFrame({"year": [2024, 2025], "china_module_exports_gw": [20.0, 20.0]}).to_csv(cal_file, index=False)
    monkeypatch.setattr(estimate, "CALIBRATION_FILE", cal_file)
    f = estimate.monthly_shipments_filled(tidy(_two_year_records()), split="imports")
    y25 = f[f["year"] == 2025].set_index("month")
    assert y25["gw_central"].sum() == pytest.approx(2.4)          # 120,000 t x 20 W/kg, kept intact
    assert y25["gw_central"].idxmax() == 2                         # Feb export <-> Mar import
    assert y25["source"].str.contains("1-month lag").all()
    assert len(f) == 24 and not f["period"].duplicated().any()


def _cal_2024_2025(monkeypatch, tmp_path):
    cal_file = tmp_path / "gw.csv"
    pd.DataFrame({"year": [2024, 2025], "china_module_exports_gw": [20.0, 20.0]}).to_csv(cal_file, index=False)
    monkeypatch.setattr(estimate, "CALIBRATION_FILE", cal_file)


def test_partial_china_months_fill_only_the_missing_months(monkeypatch, tmp_path):
    # China reports Jan-Mar 2025 (30,000 t = 0.6 GW); the rest of its 120,000 t annual total
    # (1.8 GW) is split over Apr-Dec by Pakistan's imports May 2025 - Jan 2026 (all equal here)
    _cal_2024_2025(monkeypatch, tmp_path)
    recs = _two_year_records() + series(2025, CN, PK, "X", 1e7, monthly_weight=1e7, months=range(1, 4))
    f = estimate.monthly_shipments_filled(tidy(recs), split="imports")
    y25 = f[f["year"] == 2025].set_index("month")
    assert y25["gw_central"].sum() == pytest.approx(2.4)               # annual total kept
    assert y25.loc[1:3, "gw_central"].tolist() == pytest.approx([0.2] * 3)
    assert (y25.loc[1:3, "source"] == "China monthly record").all()
    assert y25.loc[4:12, "gw_central"].tolist() == pytest.approx([0.2] * 9)
    assert y25.loc[4:12, "source"].str.startswith("Rest of China annual total after 3 monthly records").all()
    assert len(f) == 24 and not f["period"].duplicated().any()
    checks = [(i.check, i.severity) for i in estimate.check_split(f)]
    assert checks == [("monthly_split", "info")]


def test_full_china_months_replace_the_split(monkeypatch, tmp_path):
    _cal_2024_2025(monkeypatch, tmp_path)
    recs = _two_year_records() + series(2025, CN, PK, "X", 1e7, monthly_weight=1e7)
    f = estimate.monthly_shipments_filled(tidy(recs), split="imports")
    assert (f["source"] == "China monthly record").all() and len(f) == 24
    assert f[f["year"] == 2025]["gw_central"].tolist() == pytest.approx([0.2] * 12)
    assert estimate.check_split(f) == []
    # the annual-only fixture is reported as split
    f0 = estimate.monthly_shipments_filled(tidy(_two_year_records()), split="imports")
    assert [i.message[:4] for i in estimate.check_split(f0)] == ["2025"]


def test_reported_months_above_the_annual_total_warn(monkeypatch, tmp_path):
    _cal_2024_2025(monkeypatch, tmp_path)
    recs = _two_year_records() + series(2025, CN, PK, "X", 5e7, monthly_weight=5e7, months=range(1, 4))
    f = estimate.monthly_shipments_filled(tidy(recs), split="imports")
    assert f[(f["year"] == 2025) & (f["month"] > 3)]["gw_central"].sum() == 0
    assert ("monthly_split", "warning") in [(i.check, i.severity) for i in estimate.check_split(f)]


def test_installed_comparison_and_warning(monkeypatch, tmp_path):
    cal_file = tmp_path / "gw.csv"
    pd.DataFrame({"year": [2024, 2025], "china_module_exports_gw": [20.0, 20.0]}).to_csv(cal_file, index=False)
    inst_file = tmp_path / "inst.csv"
    pd.DataFrame({"source": ["Survey", "Satellite", "Future"], "method": ["s", "t", "x"],
                  "uses_trade_data": ["no", "no", "no"], "as_of": ["2025-06", "2024-12", "2027-01"],
                  "gw_low": [None] * 3, "gw_central": [1.0, 9.0, 1.0], "gw_high": [None] * 3,
                  "scope": ["d"] * 3, "url": ["u"] * 3}).to_csv(inst_file, index=False)
    monkeypatch.setattr(estimate, "CALIBRATION_FILE", cal_file)
    monkeypatch.setattr(estimate, "INSTALLED_FILE", inst_file)
    monkeypatch.setattr(estimate, "EMBER_MONTHLY_FILE", _ember_file(tmp_path))
    comp = estimate.compare_installed(tidy(_two_year_records())).set_index("source")
    assert comp.loc["Satellite", "shipped_since_2022_gw_central"] == pytest.approx(2.0)  # all of 2024
    assert pd.isna(comp.loc["Future", "shipped_since_2022_gw_central"])
    checks = [(i.check, i.severity, i.message.split(" (")[0]) for i in
              estimate.check_estimates(pd.DataFrame({"year": [], "w_per_kg": []}),
                                       pd.DataFrame({"year": [], "gw_central": [], "gw_value_crosscheck": []}),
                                       None, comp.reset_index())]
    assert ("installed_comparison", "warning", "Satellite") in checks   # 9 GW installed > 2.2 GW shipped
    assert ("installed_comparison", "info", "Future") in checks
    assert ("installed_comparison", "info", "Survey") in checks         # shipments exceed 1 GW installed
    # June 2025 falls in the annual-only year: the estimate uses Pakistan's lagged imports
    # (Feb-Jul 2025 imports = 170 of 230 for Feb 2025 - Jan 2026); China's own monthly
    # pattern (all of 2025 in Jan-Jun in the fixture) is only a check
    s = comp.loc["Survey"]
    assert s["shipped_since_2022_gw_central"] == pytest.approx(2.0 + 2.4 * 170 / 230)
    assert s["shipped_gw_central_china_monthly_split"] == pytest.approx(2.0 + 2.4)
    assert (s["shipped_since_2022_gw_low"], s["shipped_since_2022_gw_high"]) == pytest.approx(
        (s["shipped_since_2022_gw_central"] * 0.9, s["shipped_since_2022_gw_central"] * 1.1))
    assert s["gap_gw_low"] == pytest.approx(s["shipped_since_2022_gw_low"] - 1.0)
    assert s["shipped_before_2022_gw_ember"] == pytest.approx(0.5)
    # the two splits disagree by far more than 5% here, so the check warns
    assert ("split_check", "warning", "Survey") in checks


def _ember_file(tmp_path):
    """Ember-style monthly reference: 0.5 GW in 2021; 2025 weight only in January-June."""
    rows = [{"period": "202106", "year": 2021, "month": 6, "weight_kg": 1.0, "ember_gw": 0.5}]
    rows += [{"period": f"2025{m:02d}", "year": 2025, "month": m, "weight_kg": 1.0 if m <= 6 else 0.0,
              "ember_gw": 0.1} for m in range(1, 13)]
    path = tmp_path / "ember.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def test_china_monthly_split_keeps_the_annual_total(monkeypatch, tmp_path):
    cal_file = tmp_path / "gw.csv"
    pd.DataFrame({"year": [2024, 2025], "china_module_exports_gw": [20.0, 20.0]}).to_csv(cal_file, index=False)
    monkeypatch.setattr(estimate, "CALIBRATION_FILE", cal_file)
    monkeypatch.setattr(estimate, "EMBER_MONTHLY_FILE", _ember_file(tmp_path))
    y25 = estimate.monthly_shipments_filled(tidy(_two_year_records()), split="china_monthly").query("year == 2025")
    assert y25["gw_central"].tolist() == pytest.approx([0.4] * 6 + [0.0] * 6)
    assert y25["source"].str.contains("China's monthly export weights").all()
    # without the reference file it falls back to Pakistan's imports
    monkeypatch.setattr(estimate, "EMBER_MONTHLY_FILE", tmp_path / "missing.csv")
    y25b = estimate.monthly_shipments_filled(tidy(_two_year_records()), split="china_monthly").query("year == 2025")
    assert y25b["source"].str.contains("Pakistan's monthly imports").all()
    with pytest.raises(ValueError):
        estimate.monthly_shipments_filled(tidy(_two_year_records()), split="bogus")


def test_lagged_comparison_matches_codes_and_shifts_months():
    # China: modules all of 2022 at 10/month. Pakistan: old code Jan-Jun at 1/month (not comparable),
    # modules Jul 2022 - Jan 2023 at 10.5/month (5% freight).
    recs = (series(2022, CN, PK, "X", 10.0)
            + series(2022, PK, CN, "M", 1.0, code="854140", months=range(1, 7))
            + series(2022, PK, CN, "M", 10.5, months=range(7, 13))
            + [rec("202301", 10.5, reporter=PK, partner=CN, flow="M")])
    t = estimate.lagged_comparison(tidy(recs)).set_index("year")
    assert t.loc[2022, "months_compared"] == 7                       # China Jun-Dec <-> Pakistan Jul-Jan
    assert t.loc[2022, "pk_value_compared"] / t.loc[2022, "cn_value_compared"] == pytest.approx(1.05)
    # without the code and lag matching, the calendar-year ratio would look like a large shortfall
    r = estimate.reconcile_annual(tidy(recs)).set_index("year")
    assert r.loc[2022, "calendar_year_ratio"] < 0.6
    assert r.loc[2022, "value_gap_status"] == "within freight margin"


def test_lagged_comparison_with_annual_only_china():
    recs = ([rec("2025", 120.0, reporter=CN, partner=PK, flow="X")]
            + series(2025, PK, CN, "M", 11.0, months=range(2, 13))
            + [rec("202601", 11.0, reporter=PK, partner=CN, flow="M")])
    t = estimate.lagged_comparison(tidy(recs)).set_index("year")
    assert t.loc[2025, "months_compared"] == 12
    assert t.loc[2025, "pk_value_compared"] == pytest.approx(132.0)
    # missing January 2026 makes it not comparable
    t2 = estimate.lagged_comparison(tidy(recs[:-1])).set_index("year")
    assert t2.loc[2025, "months_compared"] == 0 and pd.isna(t2.loc[2025, "cn_value_compared"])


def test_reexports_compared_with_imports_and_large_ones_warn():
    main = tidy(series(2024, CN, PK, "X", 100.0) + series(2025, CN, PK, "X", 100.0))   # 1,200 a year
    small = tidy([rec("2024", 6.0, reporter=PK, partner=W, flow="X"),
                  rec("2025", 12.0, reporter=PK, partner=W, flow="X"),
                  rec("2025", 6.0, reporter=PK, partner=W, flow="RX")])
    r = estimate.reexports_annual(small, main).set_index("year")
    assert r.loc[2024, "reexport_share_of_imports"] == pytest.approx(0.005)
    assert r.loc[2025, "reexport_share_of_imports"] == pytest.approx(0.015)          # exports + re-exports
    empty = pd.DataFrame({"year": [], "gw_central": [], "gw_value_crosscheck": []})
    no_cal = pd.DataFrame({"year": [], "w_per_kg": []})
    assert estimate.check_estimates(no_cal, empty, reexports=r.reset_index()) == []    # under 2%
    large = tidy([rec("2025", 60.0, reporter=PK, partner=W, flow="X")])
    r2 = estimate.reexports_annual(large, main)
    checks2 = [(i.check, i.severity, i.message[:4]) for i in estimate.check_estimates(no_cal, empty, reexports=r2)]
    assert checks2 == [("reexports", "warning", "2025")]                              # 5% > 2%


def test_china_share_of_imports_warns_when_low():
    good = tidy(series(2024, PK, CN, "M", 99.5) + series(2024, PK, W, "M", 100.0))
    s = estimate.china_share_of_imports(good)
    assert s.loc[0, "china_share"] == pytest.approx(0.995)
    empty = pd.DataFrame({"year": [], "gw_central": [], "gw_value_crosscheck": []})
    no_cal = pd.DataFrame({"year": [], "w_per_kg": []})
    assert estimate.check_estimates(no_cal, empty, china_share=s) == []
    low = estimate.china_share_of_imports(tidy(series(2024, PK, CN, "M", 90.0) + series(2024, PK, W, "M", 100.0)))
    assert [(i.check, i.severity) for i in estimate.check_estimates(no_cal, empty, china_share=low)] == \
        [("china_share", "warning")]


def test_published_figure_outside_range_warns():
    pub = pd.DataFrame({"period_type": ["calendar_year", "calendar_year"], "period": [2024, 2025],
                        "published_gw": [30.0, 10.0], "source": ["A", "B"],
                        "gw_low": [9.0, 9.0], "gw_central": [10.0, 10.0], "gw_high": [11.0, 11.0]})
    pub["within_range"] = (pub["published_gw"] >= pub["gw_low"]) & (pub["published_gw"] <= pub["gw_high"])
    cal = pd.DataFrame({"year": [2024], "w_per_kg": [19.0]})
    cap = pd.DataFrame({"year": [2024], "gw_central": [10.0], "gw_value_crosscheck": [10.0]})
    issues = estimate.check_estimates(cal, cap, pub)
    assert [(i.check, i.severity) for i in issues] == [("published_comparison", "warning")]
    assert "2024" in issues[0].message


def test_shipping_lag_recovers_a_known_one_month_delay():
    vals = [5, 9, 3, 8, 2, 7, 6, 1, 9, 4, 8, 3, 7, 2, 6, 5, 9, 1]
    months = pd.period_range("2023-01", periods=len(vals), freq="M")
    recs = [rec(p.strftime("%Y%m"), v, reporter=CN, partner=PK, flow="X") for p, v in zip(months, vals)]
    recs += [rec((p + 1).strftime("%Y%m"), v, reporter=PK, partner=CN, flow="M") for p, v in zip(months, vals)]
    lag = estimate.shipping_lag(tidy(recs), start="202301")
    assert lag.loc[lag["correlation"].idxmax(), "lag_months"] == 1
    assert lag.loc[lag["correlation_of_changes"].idxmax(), "lag_months"] == 1
