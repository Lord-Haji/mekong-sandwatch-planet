"""P09-P10: Find boats on each date.

Inside the river channel, open water is uniform. A boat or barge is a small
patch that does not look like water: its water index (NDWI) drops and/or its
near-infrared or visible brightness jumps compared with the water around it.

Per date:
  1. water statistics from the channel's clear pixels (median and robust spread)
  2. anomaly = NDWI far below water OR brightness far from water (robust z-score)
  3. connected patches -> objects; keep boat-sized, boat-shaped ones
  4. objects touching the channel edge are tagged "at_bank" (moored or bank noise)

Output: outputs/detections.geojson (points with date, size, length, width, at_bank)
"""

from __future__ import annotations

import numpy as np
import rasterio
from pyproj import Transformer
from scipy import ndimage as ndi
from skimage.measure import label, regionprops
from skimage.morphology import binary_dilation, binary_erosion, disk

from common import OUT, PIXEL_M, WORK, read_json, write_json

Z_NDWI = 6.0          # robust z below water NDWI
Z_BRIGHT = 6.0        # robust z of NIR / red brightness vs water
MIN_PX = 6            # 54 m2  (small boat ~ 15 x 4 m)
MAX_PX = 2500         # 22,500 m2 (large barge raft / dredger group)
MAX_WIDTH_M = 80      # wider blobs are islands/sand bars, not boats
EDGE_BUFFER_PX = 3    # pixels from channel edge counted as "at bank"


def robust_z(x, ref):
    med = np.median(ref)
    mad = np.median(np.abs(ref - med)) * 1.4826 + 1e-6
    return (x - med) / mad


def detect_date(date: str, channel: np.ndarray, inner: np.ndarray, tr, to_ll):
    with rasterio.open(WORK / f"{date}_sr.tif") as s:
        sr = s.read().astype(np.float32)
    with rasterio.open(WORK / f"{date}_clear.tif") as c:
        valid = c.read(1).astype(bool)
    with rasterio.open(WORK / f"{date}_ndwi.tif") as n:
        nd = n.read(1).astype(np.float32) / 10000.0

    region = channel & valid
    if region.sum() < 10000:
        return [], 0.0
    # water reference: inner channel pixels on this date (sampled for speed)
    ref_mask = inner & valid
    idx = np.flatnonzero(ref_mask)
    if idx.size > 400000:
        idx = np.random.default_rng(0).choice(idx, 400000, replace=False)
    z_nd = np.zeros_like(nd); z_nir = np.zeros_like(nd); z_red = np.zeros_like(nd)
    z_nd[region] = robust_z(nd[region], nd.ravel()[idx])
    z_nir[region] = robust_z(sr[3][region], sr[3].ravel()[idx])
    z_red[region] = robust_z(sr[2][region], sr[2].ravel()[idx])
    anomaly = region & ((z_nd < -Z_NDWI) | (np.abs(z_nir) > Z_BRIGHT) | (np.abs(z_red) > Z_BRIGHT))
    anomaly = ndi.binary_closing(anomaly, structure=np.ones((2, 2)))  # join split hull pixels

    lab = label(anomaly, connectivity=2)
    edge = channel & ~binary_erosion(channel, disk(EDGE_BUFFER_PX))
    dets = []
    for r in regionprops(lab):
        if r.area < MIN_PX or r.area > MAX_PX:
            continue
        length = r.major_axis_length * PIXEL_M
        width = max(r.minor_axis_length * PIXEL_M, PIXEL_M)
        if width > MAX_WIDTH_M:
            continue
        coords = r.coords
        at_bank = bool(edge[coords[:, 0], coords[:, 1]].any())
        cy, cx = r.centroid
        x, y = tr * (cx + 0.5, cy + 0.5)
        lon, lat = to_ll(x, y)
        bright = float(np.median(z_nir[coords[:, 0], coords[:, 1]]))
        dets.append({
            "date": date, "lon": round(lon, 6), "lat": round(lat, 6), "x": round(x, 1), "y": round(y, 1),
            "area_m2": round(r.area * PIXEL_M**2), "length_m": round(length, 1), "width_m": round(width, 1),
            "elongation": round(length / width, 2), "at_bank": at_bank,
            "nir_z": round(bright, 1),
        })
    clear_frac = float(region.sum() / channel.sum())
    return dets, clear_frac


def main() -> None:
    dates = sorted(d for d in read_json(OUT / "preprocess_report.json")["dates"])
    with rasterio.open(WORK / "channel.tif") as c:
        channel = c.read(1).astype(bool); tr = c.transform; crs = c.crs
    inner = binary_erosion(channel, disk(10))   # >=30 m from the edge: clean water reference
    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform

    feats, per_date = [], {}
    for d in dates:
        dets, cf = detect_date(d, channel, inner, tr, to_ll)
        per_date[d] = {"detections": len(dets), "mid_river": sum(not x["at_bank"] for x in dets),
                       "channel_clear_pct": round(100 * cf, 1)}
        print(f"{d}: {len(dets)} objects ({per_date[d]['mid_river']} mid-river), channel clear {per_date[d]['channel_clear_pct']}%")
        for i, x in enumerate(dets):
            props = {k: v for k, v in x.items() if k not in ("lon", "lat")}
            props["id"] = f"{d.replace('-', '')}_{i:04d}"
            feats.append({"type": "Feature", "properties": props,
                          "geometry": {"type": "Point", "coordinates": [x["lon"], x["lat"]]}})
    write_json(OUT / "detections.geojson", {"type": "FeatureCollection", "features": feats})
    write_json(OUT / "detections_per_date.json", per_date)
    print(f"total {len(feats)} detections -> outputs/detections.geojson")


if __name__ == "__main__":
    main()
