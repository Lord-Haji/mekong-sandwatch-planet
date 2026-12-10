"""P09-P10: Find boats on each date.

Inside the river channel, open water is uniform. A boat or barge is a small
patch that does not look like water: its water index (NDWI) drops and/or its
near-infrared or visible brightness jumps compared with the water around it.

Per date:
  1. water statistics from the channel's clear pixels (median and robust spread)
  2. anomaly = NDWI far below water OR brighter than water (robust z-score);
     dark-only patches are ignored (cloud shadows and current lines look the same)
  3. connected patches -> objects; keep boat-sized, boat-shaped ones
  0. extra cloud check: large white patches (UDM2 misses small cumulus over water)
     are masked, plus the strip where their shadows fall (from the sun angle)
  4. the outer 12 m of the channel is skipped (mixed land/water pixels); objects
     within 30 m of the bank are tagged "at_bank" (moored boats, or leftover bank noise)

Output: outputs/detections.geojson (points with date, size, length, width, at_bank)
"""

from __future__ import annotations

import math

import numpy as np
import rasterio
from pyproj import Transformer
from scipy import ndimage as ndi
from skimage.filters import apply_hysteresis_threshold
from skimage.measure import label, regionprops
from skimage.morphology import binary_dilation, binary_erosion, disk

from common import OUT, PIXEL_M, RAW, WORK, read_json, write_json

Z_NDWI = 6.0          # robust z below water NDWI
Z_BRIGHT = 6.0        # robust z of NIR / red brightness above the water
MIN_PX = 10           # 90 m2: smaller specks are mostly haze and glint
MAX_PX = 2500         # 22,500 m2 (large barge raft / dredger group)
MAX_WIDTH_M = 80      # wider blobs are islands/sand bars, not boats
SKIP_EDGE_PX = 4      # ignore the outer 12 m of the channel (mixed land/water pixels)
BANK_PX = 10          # objects within 30 m of the channel edge are tagged "at bank"
LOCAL_PX = 51         # ~150 m window for the local water background
BG_Z = 3.0            # pass 1: pixels this unusual are left out of the water background
CLOUD_Z = 5.0         # blue AND near-infrared this far above the river's water = white cloud
CLOUD_Z_LOW = 2.5     # ... grown into its fainter haze edge (blue) down to this
CLOUD_GROW_PX = 30    # ... but no further than 90 m from the bright core
CLOUD_MIN_WIDTH_PX = 15  # 45 m: thinner bright strips are bank edges, not cloud
SHADOW_MAX_M = 1200   # how far from a cloud its shadow can fall
CLOUD_MIN_PX = 600    # 5,400 m2 bright core: bigger than any single boat
CLOUD_BUFFER_PX = 20  # 60 m buffer around cloud and other large anomalies


def robust_z(x, ref):
    med = np.median(ref)
    mad = np.median(np.abs(ref - med)) * 1.4826 + 1e-6
    return (x - med) / mad


def sun_angles(date: str):
    """Sun azimuth and elevation of the date's first scene (Planet metadata)."""
    for m in sorted((RAW / date).glob("*_metadata.json")):
        p = read_json(m).get("properties", {})
        if "sun_azimuth" in p:
            return float(p["sun_azimuth"]), float(p["sun_elevation"])
    return None


def shifted(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Shift a boolean grid by (dy, dx) cells without wrapping around."""
    out = np.zeros_like(a)
    h, w = a.shape
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def cloud_and_shadow(sr: np.ndarray, area: np.ndarray, ref: np.ndarray, date: str) -> np.ndarray:
    """Clouds UDM2 missed, plus where their shadows can fall.

    Cloud seed = a patch much brighter than the river's water in BOTH blue and
    near-infrared (white), at least 600 px and 45 m wide, so single boats, thin
    bright bank strips and brighter side-channel water don't qualify. The seed
    grows into its fainter haze edge (blue still above the water, within 90 m).
    Shadow = the cloud swept away from the sun for 0-1.2 km, plus 60 m.
    """
    zb = np.zeros(sr.shape[1:], dtype=np.float32); zn = np.zeros_like(zb)
    zb[area] = robust_z(sr[0][area], sr[0][ref])
    zn[area] = robust_z(sr[3][area], sr[3][ref])
    seed_mask = area & (zb > CLOUD_Z) & (zn > CLOUD_Z)
    seed = np.zeros(zb.shape, dtype=bool)
    for r in regionprops(label(seed_mask, connectivity=2)):
        if r.area >= CLOUD_MIN_PX and r.minor_axis_length >= CLOUD_MIN_WIDTH_PX:
            seed[r.coords[:, 0], r.coords[:, 1]] = True
    if not seed.any():
        return seed
    f = 4  # work on a 12 m grid for speed
    h, w = zb.shape
    def down(a):
        s = np.zeros(((h + f - 1) // f, (w + f - 1) // f), dtype=bool)
        ys, xs = np.nonzero(a); s[ys // f, xs // f] = True
        return s
    near = binary_dilation(down(seed), disk(CLOUD_GROW_PX // f))
    small = down(seed) | (down(area & (zb > CLOUD_Z_LOW)) & near)
    out = small.copy()
    sun = sun_angles(date)
    if sun:
        az = math.radians(sun[0] + 180)          # shadows point away from the sun
        dx, dy = math.sin(az), -math.cos(az)     # +x east (col), +y south (row)
        for dist_m in range(30, SHADOW_MAX_M + 1, 30):
            out |= shifted(small, int(round(dy * dist_m / (PIXEL_M * f))), int(round(dx * dist_m / (PIXEL_M * f))))
    out = binary_dilation(out, disk(max(1, CLOUD_BUFFER_PX // f)))
    return np.repeat(np.repeat(out, f, axis=0), f, axis=1)[:h, :w]


def detect_date(date: str, channel: np.ndarray, inner: np.ndarray, dist: np.ndarray, tr, to_ll):
    with rasterio.open(WORK / f"{date}_sr.tif") as s:
        sr = s.read().astype(np.float32)
    with rasterio.open(WORK / f"{date}_clear.tif") as c:
        valid = c.read(1).astype(bool)
    with rasterio.open(WORK / f"{date}_ndwi.tif") as n:
        nd = n.read(1).astype(np.float32) / 10000.0

    # Extra cloud check: Planet's UDM2 misses small cumulus over water.
    ref_all = channel & valid & (dist >= 10)
    if ref_all.sum() < 10000:
        return [], 0.0, valid & False
    cloud = cloud_and_shadow(sr, channel & valid & (dist >= SKIP_EDGE_PX), ref_all, date)
    valid = valid & ~cloud

    region = channel & valid & (dist >= SKIP_EDGE_PX)
    if region.sum() < 10000:
        return [], 0.0, valid
    # Compare each pixel with the water AROUND it (masked moving average over
    # ~150 m), so sediment plumes and different branches don't matter. The
    # spread of the residuals is measured on clean mid-channel pixels.
    # Two passes: in busy anchorages the boats themselves pull the local average
    # up, which makes plain water between them look "dark" (a halo of false
    # detections). Pass 1 finds anything unusual; pass 2 recomputes the water
    # background without it.
    rng = np.random.default_rng(0)

    def z_fields(weight_mask):
        w = weight_mask.astype(np.float32)
        den = ndi.uniform_filter(w, LOCAL_PX)
        ok = den > 0.05
        idx = np.flatnonzero(inner & weight_mask)
        if idx.size > 400000:
            idx = rng.choice(idx, 400000, replace=False)
        out = []
        for band in (nd, sr[3], sr[2]):
            local = np.zeros_like(band)
            local[ok] = ndi.uniform_filter(band * w, LOCAL_PX)[ok] / den[ok]
            resid = band - local
            z = np.zeros_like(band)
            if idx.size:
                z[region & ok] = robust_z(resid[region & ok], resid.ravel()[idx])
            out.append(z)
        return out

    z_nd, z_nir, z_red = z_fields(region)
    busy = region & ((z_nd < -BG_Z) | (np.abs(z_nir) > BG_Z) | (np.abs(z_red) > BG_Z))
    water_only = region & ~binary_dilation(busy, disk(2))
    z_nd, z_nir, z_red = z_fields(water_only)
    # only objects BRIGHTER than the water or less water-like count: dark-only
    # patches are mostly cloud shadows and current lines at 3 m
    anomaly = region & ((z_nd < -Z_NDWI) | (z_nir > Z_BRIGHT) | (z_red > Z_BRIGHT))
    anomaly = ndi.binary_closing(anomaly, structure=np.ones((2, 2)))  # join split hull pixels

    lab = label(anomaly, connectivity=2)

    dets = []
    for r in regionprops(lab):
        if r.area < MIN_PX or r.area > MAX_PX:
            continue
        if not valid[int(r.centroid[0]), int(r.centroid[1])]:
            continue
        length = r.major_axis_length * PIXEL_M
        width = max(r.minor_axis_length * PIXEL_M, PIXEL_M)
        if width > MAX_WIDTH_M:
            continue
        coords = r.coords
        at_bank = bool(dist[coords[:, 0], coords[:, 1]].min() < BANK_PX)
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
    clear_frac = float((channel & valid).sum() / channel.sum())
    return dets, clear_frac, valid


def main() -> None:
    dates = sorted(d for d in read_json(OUT / "preprocess_report.json")["dates"])
    with rasterio.open(WORK / "channel.tif") as c:
        channel = c.read(1).astype(bool); tr = c.transform; crs = c.crs
    dist = ndi.distance_transform_edt(channel)  # pixels to the nearest bank
    inner = dist >= 10                          # >=30 m from the edge: clean water reference
    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform

    feats, per_date = [], {}
    for d in dates:
        dets, cf, ok = detect_date(d, channel, inner, dist, tr, to_ll)
        # clear mask after the extra cloud check; p07 uses it for persistence
        with rasterio.open(WORK / f"{d}_clear.tif") as c:
            prof = c.profile
        with rasterio.open(WORK / f"{d}_ok.tif", "w", **prof) as o:
            o.write(ok.astype(np.uint8), 1)
        per_date[d] = {"detections": len(dets), "mid_river": sum(not x["at_bank"] for x in dets),
                       "channel_clear_pct": round(100 * cf, 1)}
        print(f"{d}: {len(dets)} objects ({per_date[d]['mid_river']} mid-river), river clear after cloud check {per_date[d]['channel_clear_pct']}%")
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







