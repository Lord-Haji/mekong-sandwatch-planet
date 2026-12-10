"""Shared paths and settings for the Mekong Sand Watch pipeline."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"                 # local only (gitignored)
RAW = DATA / "raw"                   # Planet order downloads
WORK = DATA / "work"                 # preprocessed rasters
OUT = ROOT / "outputs"               # derived, publishable results (no imagery)
WEB_DATA = ROOT / "webapp" / "data"

for _d in (RAW, WORK, OUT, WEB_DATA):
    _d.mkdir(parents=True, exist_ok=True)

# Study area: Tien River (Mekong) around Tan Chau, An Giang / Dong Thap, Vietnam
BBOX = {"west": 105.08, "south": 10.72, "east": 105.28, "north": 10.92}

# All rasters go onto this grid
TARGET_CRS = "EPSG:32648"   # UTM zone 48N
PIXEL_M = 3.0

# Dry season window(s) used for detection
SEASON_START = "2025-11-01"
SEASON_END = "2026-04-30"   # dry season Nov-Apr

RIVER_AREA = OUT / "river_area.geojson"


def load_api_key() -> str:
    if os.environ.get("PL_API_KEY"):
        return os.environ["PL_API_KEY"].strip()
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("PL_API_KEY="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("PL_API_KEY not set (environment or .env)")


def planet_headers() -> dict:
    token = base64.b64encode(f"{load_api_key()}:".encode()).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1), encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))

