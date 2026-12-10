"""P03: Search the PlanetScope archive for clear dry-season scenes over the river.

For every date it keeps the scenes that together cover the river area, and asks
Planet how much of the river is actually clear (cloud/haze free) on that date.
Output: outputs/scene_catalog.json (scene IDs, dates, clear %, coverage %).
"""

from __future__ import annotations

import argparse
import time
from collections import defaultdict

import requests
import shapely
from shapely.geometry import shape
from shapely.ops import unary_union

from common import OUT, RIVER_AREA, SEASON_END, SEASON_START, planet_headers, read_json, write_json

API = "https://api.planet.com/data/v1"
ASSETS = ["ortho_analytic_4b_sr", "ortho_udm2"]


def river_geom():
    return shape(read_json(RIVER_AREA)["features"][0]["geometry"])


def search(geom, start: str, end: str, max_cloud: float) -> list[dict]:
    body = {
        "item_types": ["PSScene"],
        "filter": {"type": "AndFilter", "config": [
            {"type": "GeometryFilter", "field_name": "geometry", "config": shapely.geometry.mapping(geom.envelope)},
            {"type": "DateRangeFilter", "field_name": "acquired",
             "config": {"gte": f"{start}T00:00:00Z", "lte": f"{end}T23:59:59Z"}},
            {"type": "RangeFilter", "field_name": "cloud_cover", "config": {"lte": max_cloud}},
            {"type": "AssetFilter", "config": ASSETS},
            {"type": "PermissionFilter", "config": ["assets:download"]},
            {"type": "StringInFilter", "field_name": "quality_category", "config": ["standard"]},
        ]},
    }
    h = planet_headers()
    r = requests.post(f"{API}/quick-search?_page_size=250", json=body, headers=h, timeout=60)
    r.raise_for_status()
    page = r.json()
    items = list(page["features"])
    while page["_links"].get("_next"):
        page = requests.get(page["_links"]["_next"], headers=h, timeout=60).json()
        items.extend(page["features"])
    return items


def clear_coverage(item_id: str, geom) -> dict | None:
    """Planet's coverage endpoint: clear % of the AOI from the scene's UDM2."""
    url = f"{API}/item-types/PSScene/items/{item_id}/coverage"
    for attempt in range(4):
        r = requests.post(url, json={"geometry": shapely.geometry.mapping(geom)},
                          headers=planet_headers(), timeout=120)
        if r.status_code == 429:
            time.sleep(5 * (attempt + 1)); continue
        if r.ok:
            return r.json()
        return None
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=SEASON_START)
    ap.add_argument("--end", default=SEASON_END)
    ap.add_argument("--max-cloud", type=float, default=0.3)
    ap.add_argument("--min-cover", type=float, default=0.9, help="share of river area the date must cover")
    args = ap.parse_args()

    river = river_geom()
    items = search(river, args.start, args.end, args.max_cloud)
    print(f"Archive hits (scene cloud <= {args.max_cloud}): {len(items)}")

    by_date = defaultdict(list)
    for it in items:
        foot = shape(it["geometry"])
        if not foot.intersects(river):
            continue
        by_date[it["properties"]["acquired"][:10]].append(it)

    dates = []
    for d in sorted(by_date):
        group = by_date[d]
        union = unary_union([shape(it["geometry"]) for it in group])
        cover = union.intersection(river).area / river.area
        if cover < args.min_cover:
            continue
        # keep only scenes that add river coverage, largest first
        group.sort(key=lambda it: -shape(it["geometry"]).intersection(river).area)
        kept, acc = [], None
        for it in group:
            f = shape(it["geometry"]).intersection(river)
            if acc is None or f.difference(acc).area / river.area > 0.02:
                kept.append(it); acc = f if acc is None else acc.union(f)
        # clear % within the river, weighted by each scene's share of the river
        # (scene-level clear_percent; the exact clear share of the river is
        #  measured later from the downloaded UDM2 masks in P05)
        clear_num, clear_den = 0.0, 0.0
        for it in kept:
            share = shape(it["geometry"]).intersection(river).area
            cp = it["properties"].get("clear_percent")
            if cp is not None:
                clear_num += cp * share; clear_den += share
        clear = clear_num / clear_den if clear_den else None
        dates.append({
            "date": d,
            "scene_ids": [it["id"] for it in kept],
            "satellites": sorted({it["properties"].get("instrument", "") for it in kept}),
            "cover_pct": round(100 * cover, 1),
            "clear_pct": None if clear is None else round(clear, 1),
            "scene_cloud": [it["properties"].get("cloud_cover") for it in kept],
        })
        print(f"{d}: {len(kept)} scene(s), cover {100*cover:5.1f}%, scene clear {clear if clear is None else round(clear,1)}%")

    write_json(OUT / "scene_catalog.json", {
        "window": [args.start, args.end],
        "dates": dates,
    })
    print(f"Dates with >= {int(100*args.min_cover)}% cover: {len(dates)} -> outputs/scene_catalog.json")


if __name__ == "__main__":
    main()

