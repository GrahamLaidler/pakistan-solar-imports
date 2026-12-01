"""Stage 1 pipeline: download -> tidy -> validate -> write.

Usage:
    uv run python -m solar_trade.run            # reuse cached raw downloads
    uv run python -m solar_trade.run --refresh  # re-download everything
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

import pandas as pd

from . import comtrade, estimate, validate
from .clean import tidy
from .config import (CSV_ENCODING, FIRST_YEAR, HS_CODES, PROCESSED_DIR, QUERIES, RAW_DIR, REEXPORT_FIRST_YEAR,
                     REEXPORT_QUERIES)


def download(refresh: bool, last_year: int) -> list[dict]:
    records: list[dict] = []
    years = [str(y) for y in range(FIRST_YEAR, last_year + 1)]
    codes = list(HS_CODES)
    for q in QUERIES:
        # Annual: all years in one call
        res = comtrade.fetch_cached(RAW_DIR, q["name"], "A", q["reporter"], q["partner"], q["flow"],
                                    years, codes, refresh)
        records += res["data"]
        # Monthly: one call per year (12 periods per call)
        for y in years:
            months = [f"{y}{m:02d}" for m in range(1, 13)]
            res = comtrade.fetch_cached(RAW_DIR, q["name"], "M", q["reporter"], q["partner"], q["flow"],
                                        months, codes, refresh)
            records += res["data"]
        print(f"  {q['name']}: downloaded", flush=True)
    return records


def download_reexports(refresh: bool, last_year: int) -> list[dict]:
    """Annual records for the re-export check (one call per query)."""
    records: list[dict] = []
    years = [str(y) for y in range(REEXPORT_FIRST_YEAR, last_year + 1)]
    for q in REEXPORT_QUERIES:
        res = comtrade.fetch_cached(RAW_DIR, q["name"], "A", q["reporter"], q["partner"], q["flow"],
                                    years, ["854140", "854143"], refresh)
        records += res["data"]
        print(f"  {q['name']}: downloaded", flush=True)
    return records


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--refresh", action="store_true", help="re-download raw data")
    args = p.parse_args(argv)

    this_year = date.today().year
    print("Downloading from UN Comtrade...", flush=True)
    records = download(args.refresh, this_year)
    df = tidy(records)
    print(f"Tidy table: {len(df)} rows", flush=True)

    issues = validate.run_all(df, last_complete_year=this_year - 1)
    cal = estimate.calibration(df)
    cap = estimate.capacity_annual(df)
    cap_m = estimate.capacity_monthly(df)
    published = estimate.compare_published(cap, cap_m)
    installed = estimate.compare_installed(df)
    rx_records = download_reexports(args.refresh, this_year)
    rx = tidy(rx_records) if rx_records else df.iloc[0:0]
    reexports = estimate.reexports_annual(rx, df)
    china_share = estimate.china_share_of_imports(df)
    filled = pd.concat([estimate.monthly_shipments_filled(df, split=s) for s in estimate.SPLIT_METHODS],
                       ignore_index=True)
    issues += estimate.check_estimates(cal, cap, published, installed, reexports, china_share)
    issues += estimate.check_split(filled[filled["split"] == estimate.SPLIT_METHODS[0]])
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(PROCESSED_DIR / "solar_trade_long.csv", index=False, encoding=CSV_ENCODING)
    (PROCESSED_DIR / "validation_report.md").write_text(
        f"*Validation report generated {date.today().isoformat()}.*\n\n" + validate.to_markdown(issues),
        encoding="utf-8")
    (PROCESSED_DIR / "validation_report.json").write_text(
        json.dumps(validate.as_records(issues), indent=1), encoding="utf-8")

    # Stage 2: reconciliation and capacity estimates
    estimate.reconcile_annual(df).to_csv(PROCESSED_DIR / "reconciliation_annual.csv", index=False, encoding=CSV_ENCODING)
    cal.to_csv(PROCESSED_DIR / "calibration_specific_power.csv", index=False, encoding=CSV_ENCODING)
    cap.to_csv(PROCESSED_DIR / "capacity_annual.csv", index=False, encoding=CSV_ENCODING)
    cap_m.to_csv(PROCESSED_DIR / "capacity_monthly.csv", index=False, encoding=CSV_ENCODING)
    published.to_csv(PROCESSED_DIR / "comparison_published.csv", index=False, encoding=CSV_ENCODING)
    installed.to_csv(PROCESSED_DIR / "comparison_installed.csv", index=False, encoding=CSV_ENCODING)
    reexports.to_csv(PROCESSED_DIR / "reexports_annual.csv", index=False, encoding=CSV_ENCODING)
    china_share.to_csv(PROCESSED_DIR / "china_share_of_imports.csv", index=False, encoding=CSV_ENCODING)
    filled.to_csv(PROCESSED_DIR / "shipments_monthly_filled.csv", index=False, encoding=CSV_ENCODING)
    estimate.shipping_lag(df).to_csv(PROCESSED_DIR / "shipping_lag.csv", index=False, encoding=CSV_ENCODING)

    n = pd.Series([i.severity for i in issues]).value_counts().to_dict() if issues else {}
    print(f"Checks: {n.get('error', 0)} errors, {n.get('warning', 0)} warnings, {n.get('info', 0)} info")
    return 1 if n.get("error", 0) else 0


if __name__ == "__main__":
    sys.exit(main())
