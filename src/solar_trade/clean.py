"""Turn raw Comtrade records into one tidy table."""
from __future__ import annotations

import pandas as pd

from .config import HS_CODES

KEY_COLS = ["freq", "period", "reporter", "partner", "flow", "hs_code"]

PRODUCT_GROUP = {
    "854140": "pv_and_led_combined",
    "854141": "led",
    "854142": "pv_cells",
    "854143": "pv_modules",
    "854149": "other",
}


def is_total_row(rec: dict) -> bool:
    """Comtrade can return breakdowns (customs procedure, transport mode, second partner)
    next to the totals. Keep only the overall totals."""
    return (
        rec.get("customsCode") == "C00"
        and rec.get("motCode") == 0
        and str(rec.get("mosCode", "0")).strip() == "0"
        and rec.get("partner2Code") == 0
    )


def tidy(records: list[dict]) -> pd.DataFrame:
    rows = []
    for r in records:
        if not is_total_row(r):
            continue
        rows.append({
            "freq": r["freqCode"],
            "period": str(r["period"]),
            "year": int(r["refYear"]),
            "month": int(r["refMonth"]) if r["freqCode"] == "M" else pd.NA,
            "reporter": r["reporterISO"],
            "partner": r["partnerISO"],
            "flow": r["flowCode"],
            "hs_code": r["cmdCode"],
            "hs_version": r["classificationCode"],
            "product_group": PRODUCT_GROUP.get(r["cmdCode"], "unknown"),
            "value_usd": r["primaryValue"],
            "value_basis": "CIF" if r["flowCode"] == "M" else "FOB",
            "net_weight_kg": r["netWgt"],
            "net_weight_estimated": bool(r["isNetWgtEstimated"]),
            "qty": r["qty"],
            "qty_unit": r.get("qtyUnitAbbr"),
            "qty_estimated": bool(r["isQtyEstimated"]),
            "is_reported": bool(r["isReported"]),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    unknown = set(df["hs_code"]) - set(HS_CODES)
    if unknown:
        raise ValueError(f"Unexpected HS codes in data: {sorted(unknown)}")
    # Comtrade reports a weight of 0 when none is available; treat as missing.
    df.loc[df["net_weight_kg"] == 0, "net_weight_kg"] = pd.NA
    df["month"] = df["month"].astype("Int64")
    return df.sort_values(KEY_COLS).reset_index(drop=True)
