"""P11-P12: Turn per-date boat detections into ranked hotspot zones, export for the web app.

Why cells and not point clustering: in busy anchorages boats sit every 30-50 m,
so linking nearby points chains a whole river stretch into one blob, and busy
shipping lanes look "persistent" just because traffic passes all the time.

Method:
  1. Split the river channel into CELL_M x CELL_M cells.
  2. For each cell and date: was the cell clear (not cloudy)? how many boats?
  3. Background = average boats per cell per clear date over the whole channel.
  4. A cell is a hotspot cell when BOTH hold:
       - boats seen on >= MIN_PERSIST of its clear dates (and >= MIN_DATES dates)
       - average boats per clear date >= DENSITY_X x background
  5. Touching hotspot cells merge into zones; big zones are split at density
     peaks at least ~450 m apart (watershed), so one zone = one cluster.
  6. Zone score = persistence x (1 + ln(average boats per visit)) -> rank.

Zones of one or two cells where the object has the same size and position on
every date are flagged "possible fixed structure" (pontoon, pier, fish cage).

Outputs:
  outputs/hotspots.geojson (zone centres + outlines), outputs/hotspots.csv,
  outputs/detection_hotspot.json, webapp/data/data.js (no Planet imagery)
"""

from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timezone

import numpy as np
import rasterio
from pyproj import Transformer
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.segmentation import watershed
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import transform as shp_transform, unary_union

from common import OUT, PIXEL_M, RIVER_AREA, WEB_DATA, WORK, read_json, write_json

CELL_M = 150
MIN_DATES = 3
MIN_PERSIST = 0.6
DENSITY_X = 3.0
MIN_CHANNEL_SHARE = 0.3   # a cell counts if >=30% of it is river channel
PEAK_SEP_CELLS = 3        # split zones at density peaks >= ~450 m apart
USE_BANK = False          # v1: mid-river only; bank objects mix moored boats with bank noise

# Places where boats gather for reasons other than mining (positions from
# OpenStreetMap). A hotspot within the radius gets a note.
LANDMARKS = [
    ("Vinh Xuong border checkpoint", 10.9119, 105.1789, 3500,
     "It is within 3.5 km of the Vinh Xuong river border checkpoint, so some of these may be cargo boats waiting for border clearance rather than sand barges."),
    ("Vinh Xuong - Thuong Phuoc ferry", 10.9010, 105.1898, 800,
     "The Vinh Xuong - Thuong Phuoc car ferry crosses the river here."),
]


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def main() -> None:
    pre = read_json(OUT / "preprocess_report.json")
    dates = sorted(pre["dates"])
    det = read_json(OUT / "detections.geojson")["features"]
    per_date = read_json(OUT / "detections_per_date.json")
    feats = [f for f in det if USE_BANK or not f["properties"]["at_bank"]]

    with rasterio.open(WORK / "channel.tif") as c:
        channel = c.read(1).astype(bool); tr = c.transform; crs = c.crs
    H, W = channel.shape
    k = int(round(CELL_M / PIXEL_M))
    gh, gw = math.ceil(H / k), math.ceil(W / k)

    def block_mean(a):
        pad = np.zeros((gh * k, gw * k), dtype=np.float32)
        pad[:H, :W] = a
        return pad.reshape(gh, k, gw, k).mean(axis=(1, 3))

    ch_share = block_mean(channel)
    cell_ok = ch_share >= MIN_CHANNEL_SHARE
    clear = np.zeros((len(dates), gh, gw), dtype=bool)
    for j, d in enumerate(dates):
        ok = WORK / f"{d}_ok.tif"   # clear mask after p06's extra cloud check
        with rasterio.open(ok if ok.exists() else WORK / f"{d}_clear.tif") as c:
            v = c.read(1).astype(bool) & channel
        clear[j] = cell_ok & (block_mean(v) >= 0.5 * ch_share)

    counts = np.zeros((len(dates), gh, gw), dtype=np.int32)
    di = {d: j for j, d in enumerate(dates)}
    cell_of = {}
    inv = ~tr
    for f in feats:
        p = f["properties"]
        col, row = inv * (p["x"], p["y"])
        gy, gx = int(row) // k, int(col) // k
        if 0 <= gy < gh and 0 <= gx < gw:
            counts[di[p["date"]], gy, gx] += 1
            cell_of[p["id"]] = (gy, gx)
    counts = np.where(clear, counts, 0)

    n_clear = clear.sum(0)
    n_seen = ((counts > 0) & clear).sum(0)
    boat_sum = counts.sum(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean_per_clear = np.where(n_clear > 0, boat_sum / n_clear, 0)
        persistence = np.where(n_clear > 0, n_seen / n_clear, 0)
    background = float(mean_per_clear[cell_ok & (n_clear > 0)].mean())
    hot = (cell_ok & (n_seen >= MIN_DATES) & (persistence >= MIN_PERSIST)
           & (mean_per_clear >= DENSITY_X * background))
    # Touching hotspot cells form zones, but a busy reach can chain into one
    # km-long blob. Split zones at density peaks >= PEAK_SEP_CELLS apart
    # (watershed on the smoothed boat density), so each zone is one cluster.
    blobs, nb = ndi.label(hot, structure=np.ones((3, 3)))
    sm = ndi.gaussian_filter(np.where(hot, mean_per_clear, 0).astype(np.float32), 1.0)
    peaks = peak_local_max(sm, min_distance=PEAK_SEP_CELLS, labels=blobs, exclude_border=False)
    markers = np.zeros(hot.shape, dtype=np.int32)
    for i, (py, px) in enumerate(peaks, 1):
        markers[py, px] = i
    for b in range(1, nb + 1):          # every blob needs at least one marker
        m = blobs == b
        if not markers[m].any():
            idx = np.argmax(np.where(m, sm, -1)); markers.flat[idx] = markers.max() + 1
    zones = watershed(-sm, markers, mask=hot, connectivity=2)
    nz = int(zones.max())
    print(f"background {background:.3f} boats/cell/date; hotspot cells {int(hot.sum())}; "
          f"{nb} connected areas split into {nz} zones")

    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
    rivers = [(f["properties"]["river"], shape(f["geometry"]).buffer(0.001))
              for f in read_json(OUT / "rivers_named.geojson")["features"]]

    def river_of(lon, lat):
        p = Point(lon, lat)
        for name, g in rivers:
            if g.contains(p):
                return name
        return "Side channel"

    det_by_cell = {}
    for f in feats:
        c = cell_of.get(f["properties"]["id"])
        if c:
            det_by_cell.setdefault(c, []).append(f)

    hotspots = []
    for z in range(1, nz + 1):
        cells = list(zip(*np.nonzero(zones == z)))
        zc = np.zeros((len(dates),), dtype=np.int32)
        zclear = np.zeros((len(dates),), dtype=bool)
        for gy, gx in cells:
            zc += counts[:, gy, gx]
        # zone is "clear" on a date when most of its cells are
        zclear = np.array([np.mean([clear[j, gy, gx] for gy, gx in cells]) >= 0.5 for j in range(len(dates))])
        seen = [d for j, d in enumerate(dates) if zclear[j] and zc[j] > 0]
        clear_dates = [d for j, d in enumerate(dates) if zclear[j]]
        if len(seen) < MIN_DATES or not clear_dates:
            continue
        persist = len(seen) / len(clear_dates)
        per_visit = {d: int(zc[dates.index(d)]) for d in seen}
        mean_boats = float(np.mean([zc[j] for j in range(len(dates)) if zclear[j]]))
        zfeats = [f for c in cells for f in det_by_cell.get(c, []) if f["properties"]["date"] in clear_dates]
        polys = []
        for gy, gx in cells:
            x0, y0 = tr * (gx * k, gy * k)
            x1, y1 = tr * ((gx + 1) * k, (gy + 1) * k)
            polys.append(box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
        zone_utm = unary_union(polys)
        cx, cy = zone_utm.centroid.x, zone_utm.centroid.y
        lon, lat = to_ll(cx, cy)
        zone_ll = shp_transform(to_ll, zone_utm.simplify(1))
        areas = np.array([f["properties"]["area_m2"] for f in zfeats], dtype=float)
        lens = [f["properties"]["length_m"] for f in zfeats]
        pos = np.array([[f["properties"]["x"], f["properties"]["y"]] for f in zfeats])
        spread = float(np.sqrt(((pos - pos.mean(0)) ** 2).sum(1)).mean()) if len(pos) else 0.0
        area_cv = float(areas.std() / areas.mean()) if len(areas) and areas.mean() else 0.0
        fixed = (len(cells) <= 2 and persist >= 0.99 and len(seen) >= 4
                 and max(per_visit.values()) <= 2 and spread < 2 * PIXEL_M + 3 and area_cv < 0.25)
        dens = mean_boats / len(cells) / max(background, 1e-9)
        hotspots.append({
            "lon": round(lon, 6), "lat": round(lat, 6), "zone": mapping(zone_ll),
            "cells": len(cells), "zone_km2": round(zone_utm.area / 1e6, 3),
            "dates_seen": seen, "dates_clear": clear_dates, "boats_per_date": per_visit,
            "n_seen": len(seen), "n_clear": len(clear_dates), "persistence": round(persist, 3),
            "mean_boats": round(mean_boats, 1), "max_boats": int(max(per_visit.values())),
            "density_x": round(dens, 1),
            "median_length_m": round(float(np.median(lens)), 1) if lens else None,
            "median_area_m2": int(np.median(areas)) if len(areas) else None,
            "position_spread_m": round(spread, 1), "possible_fixed_structure": bool(fixed),
            "score": round(persist * (1 + math.log(max(mean_boats, 1))), 3),
            "reach": river_of(lon, lat),
            "detection_ids": [f["properties"]["id"] for f in zfeats],
        })

    # Context: places where boats gather for reasons other than mining
    for h in hotspots:
        h["near"] = [note for name, la, lo, radius_m, note in LANDMARKS
                     if haversine_m(h["lat"], h["lon"], la, lo) <= radius_m]

    hotspots.sort(key=lambda h: (-h["score"], -h["mean_boats"]))
    for r, h in enumerate(hotspots, 1):
        h["id"] = f"H{r:02d}"; h["rank"] = r
        why = (f"The images show boats here on {h['n_seen']} of {h['n_clear']} clear dates "
               f"({round(100 * h['persistence'])}%), {h['mean_boats']:g} on average per date and up to {h['max_boats']}. "
               f"That is about {h['density_x']:g} times the boat density of an average stretch of this river. "
               f"The zone covers {h['zone_km2']:g} km².")
        if h["possible_fixed_structure"]:
            why += (" The object has the same size and position on every date, so it may be a fixed structure"
                    " such as a pontoon, pier or fish cage.")
        for note in h["near"]:
            why += " " + note
        h["why"] = why

    hs_ids = {did: h["id"] for h in hotspots for did in h["detection_ids"]}
    write_json(OUT / "detection_hotspot.json", hs_ids)

    hs_geo = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {k_: v for k_, v in h.items() if k_ not in ("lon", "lat", "detection_ids")},
         "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]}} for h in hotspots]}
    write_json(OUT / "hotspots.geojson", hs_geo)
    cols = ["id", "rank", "lat", "lon", "reach", "cells", "zone_km2", "n_seen", "n_clear", "persistence",
            "mean_boats", "max_boats", "density_x", "median_length_m", "possible_fixed_structure", "score", "dates_seen", "why"]
    with open(OUT / "hotspots.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(cols)
        for h in hotspots:
            w.writerow([";".join(h[c]) if c == "dates_seen" else h[c] for c in cols])

    det_small = [{"id": f["properties"]["id"], "date": f["properties"]["date"],
                  "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1],
                  "length_m": f["properties"]["length_m"], "area_m2": f["properties"]["area_m2"],
                  "hotspot": hs_ids.get(f["properties"]["id"])} for f in feats]
    review = OUT / "review_results.json"
    data = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "area": "Tien and Hau rivers (Mekong) around Tan Chau, An Giang, Vietnam",
        "reaches": sorted({h["reach"] for h in hotspots}),
        "dates": dates,
        "per_date": {d: {**per_date.get(d, {}), "clear_pct": per_date.get(d, {}).get("channel_clear_pct", pre["dates"][d]["clear_pct"])} for d in dates},
        "params": {"cell_m": CELL_M, "min_dates": MIN_DATES, "min_persistence": MIN_PERSIST,
                   "density_x": DENSITY_X, "background_per_cell": round(background, 3), "pixel_m": PIXEL_M,
                   "source": "PlanetScope 3 m surface reflectance (harmonized), UDM2 cloud mask"},
        "channel_km2": pre["channel_km2"],
        "river": read_json(RIVER_AREA),
        "hotspots": hs_geo,
        "detections": det_small,
        "review": read_json(review) if review.exists() else None,
    }
    (WEB_DATA / "data.js").write_text("window.SW_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"{len(hotspots)} hotspot zones -> outputs/hotspots.geojson, webapp/data/data.js")
    for h in hotspots[:15]:
        print(f"  {h['id']} {h['reach']:12s} cells {h['cells']:2d} seen {h['n_seen']}/{h['n_clear']} "
              f"boats/date {h['mean_boats']:5.1f} x{h['density_x']:5.1f} fixed={h['possible_fixed_structure']}")


if __name__ == "__main__":
    main()


