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
