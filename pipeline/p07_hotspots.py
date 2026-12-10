"""P11-P12: Group detections across dates into hotspots, rank them, export for the web app.

A hotspot is a place where boats are seen again and again:
  - detections from all dates are grouped if they lie within LINK_M of each other
  - persistence = dates with a boat there / dates that spot was clear (not cloudy)
  - hotspot if seen on >= MIN_DATES dates and persistence >= MIN_PERSIST
  - score = persistence x (1 + ln(average boats per visit))  -> ranking

Places seen on every date with the same size and position are flagged
"possible fixed structure" (pontoon, pier, fish cage): they persist but may not be mining.

Outputs:
  outputs/hotspots.geojson, outputs/hotspots.csv
  webapp/data/data.js  (everything the web app needs; no Planet imagery)
"""

from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timezone

import numpy as np
import rasterio
from shapely.geometry import Point, shape
from sklearn.cluster import DBSCAN

from common import OUT, PIXEL_M, RIVER_AREA, WEB_DATA, WORK, read_json, write_json

LINK_M = 45          # detections closer than this belong to the same place
MIN_DATES = 3
MIN_PERSIST = 0.35
USE_BANK = True      # include moored-at-bank boats (barges often moor at the bank)


def clear_at(points_xy, dates, tr):
    """For each point, which dates were clear at that pixel."""
    out = np.zeros((len(points_xy), len(dates)), dtype=bool)
    inv = ~tr
    cols_rows = [inv * (x, y) for x, y in points_xy]
    for j, d in enumerate(dates):
        with rasterio.open(WORK / f"{d}_clear.tif") as c:
            arr = c.read(1)
        h, w = arr.shape
        for i, (c_, r_) in enumerate(cols_rows):
            r, c2 = int(r_), int(c_)
            if 0 <= r < h and 0 <= c2 < w:
                y0, y1 = max(0, r - 3), min(h, r + 4); x0, x1 = max(0, c2 - 3), min(w, c2 + 4)
                out[i, j] = arr[y0:y1, x0:x1].mean() > 0.5
    return out


def main() -> None:
    pre = read_json(OUT / "preprocess_report.json")
    dates = sorted(pre["dates"])
    det = read_json(OUT / "detections.geojson")["features"]
    per_date = read_json(OUT / "detections_per_date.json")
    feats = [f for f in det if USE_BANK or not f["properties"]["at_bank"]]
    with rasterio.open(WORK / "channel.tif") as c:
        tr = c.transform

    xy = np.array([[f["properties"]["x"], f["properties"]["y"]] for f in feats])
    labels = DBSCAN(eps=LINK_M, min_samples=1).fit_predict(xy) if len(xy) else np.array([])

    groups = {}
    for f, l in zip(feats, labels):
        groups.setdefault(int(l), []).append(f)

    centers = {l: np.mean([[g["properties"]["x"], g["properties"]["y"]] for g in fs], axis=0) for l, fs in groups.items()}
    keys = list(groups)
    clear = clear_at([centers[k] for k in keys], dates, tr)

    rivers = [(f["properties"]["river"], shape(f["geometry"]).buffer(0.001))
              for f in read_json(OUT / "rivers_named.geojson")["features"]]

    def reach(lon, lat):
        p = Point(lon, lat)
        for name, g in rivers:
            if g.contains(p):
                return name
        return "Side channel"

    hotspots = []
    for i, k in enumerate(keys):
        fs = groups[k]
        seen = sorted({f["properties"]["date"] for f in fs})
        clear_dates = [d for d, c in zip(dates, clear[i]) if c] or seen
        clear_dates = sorted(set(clear_dates) | set(seen))
        persistence = len(seen) / len(clear_dates)
        if len(seen) < MIN_DATES or persistence < MIN_PERSIST:
            continue
        counts = {d: sum(1 for f in fs if f["properties"]["date"] == d) for d in seen}
        mean_boats = float(np.mean(list(counts.values())))
        areas = np.array([f["properties"]["area_m2"] for f in fs], dtype=float)
        lons = [f["geometry"]["coordinates"][0] for f in fs]; lats = [f["geometry"]["coordinates"][1] for f in fs]
        pos = np.array([[f["properties"]["x"], f["properties"]["y"]] for f in fs])
        spread = float(np.sqrt(((pos - pos.mean(0)) ** 2).sum(1)).mean())
        area_cv = float(areas.std() / areas.mean()) if areas.mean() else 0
        fixed = (persistence >= 0.99 and len(seen) >= 4 and spread < 2 * PIXEL_M and area_cv < 0.2)
        at_bank_share = float(np.mean([f["properties"]["at_bank"] for f in fs]))
        score = persistence * (1 + math.log(max(mean_boats, 1)))
        hotspots.append({
            "lon": round(float(np.mean(lons)), 6), "lat": round(float(np.mean(lats)), 6),
            "dates_seen": seen, "dates_clear": clear_dates, "boats_per_date": counts,
            "n_seen": len(seen), "n_clear": len(clear_dates),
            "persistence": round(persistence, 3), "mean_boats": round(mean_boats, 2),
            "max_boats": int(max(counts.values())), "median_area_m2": int(np.median(areas)),
            "median_length_m": round(float(np.median([f["properties"]["length_m"] for f in fs])), 1),
            "position_spread_m": round(spread, 1), "at_bank_share": round(at_bank_share, 2),
            "possible_fixed_structure": bool(fixed), "score": round(score, 3),
            "reach": reach(float(np.mean(lons)), float(np.mean(lats))),
            "detection_ids": [f["properties"]["id"] for f in fs],
        })

    hotspots.sort(key=lambda h: (-h["score"], -h["n_seen"]))
    for r, h in enumerate(hotspots, 1):
        h["id"] = f"H{r:03d}"; h["rank"] = r
        why = (f"Boats seen on {h['n_seen']} of {h['n_clear']} clear dates "
               f"({round(100 * h['persistence'])}%), on average {h['mean_boats']:g} per visit "
               f"(up to {h['max_boats']}). Typical object {h['median_length_m']:g} m long.")
        if h["at_bank_share"] >= 0.5:
            why += " Mostly moored at the riverbank."
        if h["possible_fixed_structure"]:
            why += " Same size and position every time: may be a fixed structure (pontoon, pier or fish cage) rather than moving barges."
        h["why"] = why

    hs_ids = {}
    for h in hotspots:
        for did in h["detection_ids"]:
            hs_ids[did] = h["id"]
    write_json(OUT / "detection_hotspot.json", hs_ids)

    hs_geo = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {k: v for k, v in h.items() if k not in ("lon", "lat", "detection_ids")},
         "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]}} for h in hotspots]}
    write_json(OUT / "hotspots.geojson", hs_geo)
    with open(OUT / "hotspots.csv", "w", newline="", encoding="utf-8") as fh:
        cols = ["id", "rank", "lat", "lon", "reach", "n_seen", "n_clear", "persistence", "mean_boats", "max_boats",
                "median_length_m", "median_area_m2", "at_bank_share", "possible_fixed_structure", "score", "dates_seen", "why"]
        w = csv.writer(fh); w.writerow(cols)
        for h in hotspots:
            w.writerow([";".join(h[c]) if c == "dates_seen" else h[c] for c in cols])

    det_small = [{"id": f["properties"]["id"], "date": f["properties"]["date"],
                  "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1],
                  "length_m": f["properties"]["length_m"], "area_m2": f["properties"]["area_m2"],
                  "at_bank": f["properties"]["at_bank"], "hotspot": hs_ids.get(f["properties"]["id"])}
                 for f in det]
    review = OUT / "review_results.json"
    data = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "area": "Tien and Hau rivers (Mekong) around Tan Chau, An Giang, Vietnam",
        "reaches": sorted({h["reach"] for h in hotspots}),
        "dates": dates,
        "per_date": {d: {**per_date.get(d, {}), "clear_pct": pre["dates"][d]["clear_pct"]} for d in dates},
        "params": {"link_m": LINK_M, "min_dates": MIN_DATES, "min_persistence": MIN_PERSIST,
                   "pixel_m": PIXEL_M, "source": "PlanetScope 3 m surface reflectance (harmonized), UDM2 cloud mask"},
        "channel_km2": pre["channel_km2"],
        "river": read_json(RIVER_AREA),
        "hotspots": hs_geo,
        "detections": det_small,
        "review": read_json(review) if review.exists() else None,
    }
    (WEB_DATA / "data.js").write_text("window.SW_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"{len(groups)} places, {len(hotspots)} hotspots -> outputs/hotspots.geojson, webapp/data/data.js")
    for h in hotspots[:10]:
        print(f"  {h['id']} {h['reach']:7s} seen {h['n_seen']}/{h['n_clear']} boats~{h['mean_boats']} len~{h['median_length_m']}m bank={h['at_bank_share']} fixed={h['possible_fixed_structure']}")


if __name__ == "__main__":
    main()

