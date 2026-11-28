"""Minimal UN Comtrade API client with rate limiting, retries and raw caching."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_URL = "https://comtradeapi.un.org/data/v1/get/C/{freq}/HS"
MIN_INTERVAL_S = 1.5  # free tier allows about one call per second
_last_call = 0.0


class ComtradeError(RuntimeError):
    pass


def _api_key() -> str:
    load_dotenv()
    key = os.environ.get("COMTRADE_API_KEY")
    if not key:
        raise ComtradeError("COMTRADE_API_KEY not set (put it in .env or the environment).")
    return key


def fetch(freq: str, reporter: int, partner: int, flow: str, periods: list[str],
          cmd_codes: list[str], max_retries: int = 5) -> dict:
    """Call the Comtrade 'get' endpoint once and return the parsed JSON."""
    global _last_call
    params = {
        "reporterCode": str(reporter),
        "partnerCode": str(partner),
        "flowCode": flow,
        "period": ",".join(periods),
        "cmdCode": ",".join(cmd_codes),
        "includeDesc": "true",
    }
    headers = {"Ocp-Apim-Subscription-Key": _api_key()}
    for attempt in range(1, max_retries + 1):
        wait = MIN_INTERVAL_S - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()
        r = requests.get(BASE_URL.format(freq=freq), params=params, headers=headers, timeout=120)
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(5 * attempt)
            continue
        if r.status_code != 200:
            raise ComtradeError(f"HTTP {r.status_code}: {r.text[:300]}")
        payload = r.json()
        if payload.get("error"):
            raise ComtradeError(f"API error: {payload['error']}")
        return payload
    raise ComtradeError(f"Gave up after {max_retries} attempts ({params})")


def fetch_cached(raw_dir: Path, name: str, freq: str, reporter: int, partner: int, flow: str,
                 periods: list[str], cmd_codes: list[str], refresh: bool = False) -> dict:
    """Fetch and save the raw response with metadata; reuse the saved copy unless refresh."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{name}_{freq}_{periods[0]}_{periods[-1]}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    payload = fetch(freq, reporter, partner, flow, periods, cmd_codes)
    record = {
        "query": {"name": name, "freq": freq, "reporter": reporter, "partner": partner,
                  "flow": flow, "periods": periods, "cmd_codes": cmd_codes},
        "downloaded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": payload.get("count"),
        "data": payload.get("data", []),
    }
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return record
