"""Settings for the China-Pakistan solar trade pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"

# UN Comtrade numeric reporter/partner codes
CHINA = 156
PAKISTAN = 586
WORLD = 0

FIRST_YEAR = 2017

# HS codes. Before HS 2022, PV cells, PV modules and LEDs shared 854140.
# From HS 2022 they are split.
HS_CODES = {
    "854140": "PV cells/modules and LEDs combined (HS 2017)",
    "854141": "LEDs (HS 2022)",
    "854142": "PV cells, not assembled (HS 2022)",
    "854143": "PV modules/panels (HS 2022)",
    "854149": "Other photosensitive devices (HS 2022)",
}

# Each query: who reports, which flow, which partner.
# The same trade seen from both sides ("mirror" records), plus China's
# exports to the world for context.
QUERIES = [
    {"name": "china_exports_to_pakistan", "reporter": CHINA, "partner": PAKISTAN, "flow": "X"},
    {"name": "pakistan_imports_from_china", "reporter": PAKISTAN, "partner": CHINA, "flow": "M"},
    {"name": "pakistan_imports_from_world", "reporter": PAKISTAN, "partner": WORLD, "flow": "M"},
    {"name": "china_exports_to_world", "reporter": CHINA, "partner": WORLD, "flow": "X"},
]

AFGHANISTAN = 4
REEXPORT_FIRST_YEAR = 2022  # modules have their own code from 2022

# Re-export check (annual only): does Pakistan record selling panels on, and does
# Afghanistan (the most likely destination) record buying them? "RX" = re-exports.
REEXPORT_QUERIES = [
    {"name": "pakistan_exports_to_world", "reporter": PAKISTAN, "partner": WORLD, "flow": "X"},
    {"name": "pakistan_reexports_to_world", "reporter": PAKISTAN, "partner": WORLD, "flow": "RX"},
    {"name": "pakistan_exports_to_afghanistan", "reporter": PAKISTAN, "partner": AFGHANISTAN, "flow": "X"},
    {"name": "afghanistan_imports_from_pakistan", "reporter": AFGHANISTAN, "partner": PAKISTAN, "flow": "M"},
]
