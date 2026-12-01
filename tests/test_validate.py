"""Each check must pass on clean data and fail on deliberately broken data."""
import pandas as pd
import pytest

from solar_trade import validate
from solar_trade.clean import tidy


def rec(period, value, weight=None, w_est=False, qty=None, reporter=("PAK", 586), partner=("CHN", 156),
        flow="M", code="854143", freq=None, **extra):
    freq = freq or ("M" if len(str(period)) == 6 else "A")
    year = int(str(period)[:4])
    r = {
        "freqCode": freq, "period": str(period), "refYear": year,
        "refMonth": int(str(period)[4:]) if freq == "M" else 52,
        "reporterISO": reporter[0], "partnerISO": partner[0], "flowCode": flow,
        "cmdCode": code, "classificationCode": "H6" if year >= 2022 else "H5",
        "primaryValue": value, "netWgt": weight, "isNetWgtEstimated": w_est,
        "qty": qty, "qtyUnitAbbr": "u" if qty else None, "isQtyEstimated": False, "isReported": True,
        "customsCode": "C00", "motCode": 0, "mosCode": "0", "partner2Code": 0,
    }
    r.update(extra)
    return r


def clean_year(year=2024, ratio_fixed=False):
    """12 months + annual for one series, with genuinely varying weights."""
    recs = [rec(f"{year}{m:02d}", 100.0 + m, weight=(100.0 + m) * (0.3 if ratio_fixed else 0.3 + m / 100),
                w_est=ratio_fixed, qty=2.0 + (m % 3) * 0.1) for m in range(1, 13)]
    recs.append(rec(str(year), sum(100.0 + m for m in range(1, 13))))
    return recs


def severities(issues, check):
    return [i.severity for i in issues if i.check == check]


def test_clean_data_passes_all_checks():
    df = tidy(clean_year())
    assert validate.run_all(df, last_complete_year=2024) == []


def test_collapsing_latest_months_warn():
    steady = clean_year(2023) + clean_year(2024)
    assert validate.check_recent_months_low(tidy(steady)) == []
    broken = [r if r["period"] not in ("202411", "202412") else {**r, "primaryValue": 10.0} for r in steady]
    issues = validate.check_recent_months_low(tidy(broken))
    assert severities(issues, "recent_months_low") == ["warning"]
    assert "202411" in issues[0].message and "202412" in issues[0].message


def test_breakdown_rows_are_dropped_not_duplicated():
    recs = clean_year() + [rec("202401", 5.0, motCode=2100)]  # a transport-mode breakdown row
    df = tidy(recs)
    assert validate.check_unique_keys(df) == []
    assert len(df) == 13


def test_duplicate_keys_fail():
    df = tidy(clean_year())
    broken = pd.concat([df, df.iloc[[0]]])
    assert severities(validate.check_unique_keys(broken), "unique_keys") == ["error"]


def test_negative_value_fails():
    df = tidy(clean_year())
    df.loc[0, "value_usd"] = -1
    assert "error" in severities(validate.check_values(df), "values")


def test_missing_month_warns():
    recs = [r for r in clean_year() if r["period"] != "202405"]
    issues = validate.check_monthly_completeness(tidy(recs), last_complete_year=2024)
    assert severities(issues, "monthly_completeness") == ["warning"]
    assert "[5]" in issues[0].message


def test_months_disagreeing_with_annual_warn():
    recs = clean_year()
    recs[-1]["primaryValue"] *= 1.10  # annual 10% higher than months
    assert severities(validate.check_monthly_vs_annual(tidy(recs)), "monthly_vs_annual") == ["warning"]


def test_bilateral_above_world_fails():
    recs = clean_year() + [rec("2024", 10.0, partner=("W00", 0))]  # world smaller than one partner
    assert "error" in severities(validate.check_bilateral_within_world(tidy(recs)), "bilateral_within_world")


def test_weights_derived_from_value_are_flagged():
    assert validate.check_derived_weights(tidy(clean_year(ratio_fixed=False))) == []
    issues = validate.check_derived_weights(tidy(clean_year(ratio_fixed=True)))
    assert severities(issues, "derived_weights") == ["warning"]


def test_quantity_outlier_is_flagged():
    recs = clean_year()
    recs[8]["qty"] = 1000.0  # September: implausible item count
    issues = validate.check_unit_value_outliers(tidy(recs))
    assert len(issues) == 1 and "202409" in issues[0].message


def test_old_code_after_2022_warns():
    recs = clean_year() + [rec("202401", 50.0, code="854140")]
    assert severities(validate.check_hs_versions(tidy(recs)), "hs_versions") == ["warning"]


def test_unexpected_hs_code_raises():
    with pytest.raises(ValueError):
        tidy([rec("202401", 1.0, code="999999")])


def test_record_limit_passes_below_warning_level():
    df = tidy(clean_year())  # 13 records
    assert validate.check_record_limit(df, limit=100) == []


def test_record_limit_warns_when_close():
    df = tidy(clean_year())
    assert severities(validate.check_record_limit(df, limit=14), "record_limit") == ["warning"]


def test_record_limit_fails_at_limit():
    df = tidy(clean_year())
    assert severities(validate.check_record_limit(df, limit=13), "record_limit") == ["error"]
    assert severities(validate.check_record_limit(df, limit=10), "record_limit") == ["error"]
