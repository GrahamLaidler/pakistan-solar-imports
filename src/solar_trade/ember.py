"""Reference figures from Ember's China solar exports data (CC-BY-4.0), used to put
panels shipped before 2022 into context. Ember converts China's customs export value
to capacity using average monthly prices per watt; before 2022 it uses China's 8-digit
code 85414020 (solar cells, excluding LEDs), which UN Comtrade's 6-digit codes can't separate.

Usage:
    uv run python -m solar_trade.ember            # use the saved download if present
    uv run python -m solar_trade.ember --refresh  # re-download

Writes data/reference/ember_pakistan_panels_monthly.csv (small, committed): China's
monthly panel exports to Pakistan as recorded by Chinese customs, with Ember's capacity
estimate. Used for (a) panels shipped before 2022 and (b) the monthly pattern of years
for which UN Comtrade has only China's annual total.
The full download stays in data/raw/ember/ (not committed).
"""
from __future__ import annotations

import argparse
from datetime import date

import pandas as pd
import requests

from .config import CSV_ENCODING, RAW_DIR, ROOT

URL = "https://files.ember-energy.org/public-downloads/customs/outputs/mart_solar_exports_full_release_monthly.csv"
RAW_FILE = RAW_DIR / "ember" / "mart_solar_exports_full_release_monthly.csv"
OUT_FILE = ROOT / "data" / "reference" / "ember_pakistan_panels_monthly.csv"


def download(refresh: bool = False) -> None:
    if RAW_FILE.exists() and not refresh:
        return
    RAW_FILE.parent.mkdir(parents=True, exist_ok=True)
    r = requests.get(URL, timeout=120)
    r.raise_for_status()
    RAW_FILE.write_bytes(r.content)


def pakistan_panels(path=RAW_FILE) -> pd.DataFrame:
    """Monthly panel exports from China to Pakistan: period, year, month, code, value,
    weight and Ember's capacity estimate (GW)."""
    e = pd.read_csv(path, encoding="utf-8")
    p = e[(e["Area"] == "Pakistan") & (e["Commodity type"] == "Panels")].copy()
    d = pd.to_datetime(p["Date"])
    out = pd.DataFrame({"period": d.dt.strftime("%Y%m"), "year": d.dt.year, "month": d.dt.month,
                        "commodity_code": p["Commodity code"].astype(str), "value_usd": p["Amount (USD)"],
                        "weight_kg": p["Amount (kg)"], "ember_gw": p["Capacity (MW)"] / 1000})
    if out["period"].duplicated().any():
        raise ValueError("Ember data: more than one panel row per month for Pakistan")
    return out.sort_values("period").reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args(argv)
    download(args.refresh)
    out = pakistan_panels()
    out["source"] = f"Ember, China solar exports data (CC-BY-4.0), downloaded {date.today().isoformat()}"
    out["url"] = URL
    out.to_csv(OUT_FILE, index=False, encoding=CSV_ENCODING)
    print(out.groupby("year").agg(months=("month", "count"), gw=("ember_gw", "sum"),
                                  weight_kg=("weight_kg", "sum")).to_string())
    pre = out.loc[out["year"] < 2022, "ember_gw"].sum()
    since = out.loc[(out["period"] >= "202201") & (out["period"] <= "202506"), "ember_gw"].sum()
    print(f"Before 2022: {pre:.2f} GW; Jan 2022 - Jun 2025: {since:.2f} GW; total to Jun 2025: {pre + since:.2f} GW")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
