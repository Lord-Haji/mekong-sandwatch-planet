"""P05-P08: Preprocess the downloaded PlanetScope scenes.

For every ordered date:
  P05  keep only pixels Planet's UDM2 mask marks as clear (no cloud, haze, shadow)
  P06  mosaic that date's scenes onto one shared 3 m UTM 48N grid inside the river area
  P07  line the date up with a reference date (sub-pixel shift from phase correlation)
  P08  compute the water index NDWI = (green - NIR) / (green + NIR) and a water mask

Then, across all dates:
  - water frequency (share of clear dates each pixel was water)
  - river channel = water on most dates, with small holes (boats) filled in

Outputs (local only, under data/work/):
  <date>_sr.tif      4-band surface reflectance (x10000), aligned
  <date>_clear.tif   1 = clear observation, 0 = no data / cloud
  <date>_ndwi.tif    NDWI x10000 (int16)
  channel.tif        river channel mask used for detection
Derived stats (publishable) go to outputs/preprocess_report.json.
"""

from __future__ import annotations

import glob
import re
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import reproject
from scipy import ndimage as ndi
from shapely.geometry import shape
from shapely.ops import transform as shp_transform
from pyproj import Transformer
from skimage.filters import threshold_otsu
from skimage.morphology import remove_small_holes, remove_small_objects, disk, binary_opening
from skimage.registration import phase_cross_correlation

from common import OUT, PIXEL_M, RAW, RIVER_AREA, TARGET_CRS, WORK, read_json, write_json

MAX_SHIFT_PX = 6          # ignore registration results larger than 18 m (likely wrong)
CHANNEL_MIN_FREQ = 0.5    # water on at least half of the clear dates
BOAT_HOLE_PX = 4000       # fill holes up to 36,000 m2 inside the channel (boats, small barge groups)
SCENE_ID = re.compile(r"(\d{8}_\d{6}_\d{2}_[0-9a-f]{4}|\d{8}_\d{6}_[0-9a-f]{4})")


def grid():
    g = shape(read_json(RIVER_AREA)["features"][0]["geometry"])
    u = shp_transform(Transformer.from_crs("EPSG:4326", TARGET_CRS, always_xy=True).transform, g)
    x0, y0, x1, y1 = u.bounds
    x0 = np.floor(x0 / PIXEL_M) * PIXEL_M; y1 = np.ceil(y1 / PIXEL_M) * PIXEL_M
    w = int(np.ceil((x1 - x0) / PIXEL_M)); h = int(np.ceil((y1 - y0) / PIXEL_M))
    tr = from_origin(x0, y1, PIXEL_M, PIXEL_M)
    aoi = rasterize([(u, 1)], out_shape=(h, w), transform=tr, fill=0, dtype="uint8").astype(bool)
    return tr, (h, w), aoi


def profile(tr, shape_hw, count, dtype, nodata=0):
    return {"driver": "GTiff", "height": shape_hw[0], "width": shape_hw[1], "count": count,
            "dtype": dtype, "crs": TARGET_CRS, "transform": tr, "nodata": nodata,
            "compress": "deflate", "predictor": 2 if dtype != "uint8" else 1, "tiled": True,
            "blockxsize": 512, "blockysize": 512, "BIGTIFF": "IF_SAFER"}


def scene_pairs(date_dir: Path):
    srs = sorted(glob.glob(str(date_dir / "*AnalyticMS_SR*.tif")))
    udms = {SCENE_ID.search(Path(u).name).group(1): u
            for u in glob.glob(str(date_dir / "*udm2*.tif")) if SCENE_ID.search(Path(u).name)}
    pairs = []
    for s in srs:
        m = SCENE_ID.search(Path(s).name)
        if m and m.group(1) in udms:
            pairs.append((s, udms[m.group(1)]))
    return pairs


def mosaic_date(date: str, tr, shape_hw, aoi):
    """P05 + P06: clear-pixel mosaic of one date on the shared grid."""
    h, w = shape_hw
    sr = np.zeros((4, h, w), dtype=np.uint16)
    filled = np.zeros((h, w), dtype=bool)
    pairs = scene_pairs(RAW / date)
    if not pairs:
        raise FileNotFoundError(f"no SR/UDM2 pairs in {RAW / date}")
    tmp = np.zeros((h, w), dtype=np.float32)
    clr = np.zeros((h, w), dtype=np.uint8)
    for s_path, u_path in pairs:
        with rasterio.open(u_path) as u:
            clr[:] = 0
            reproject(rasterio.band(u, 1), clr, dst_transform=tr, dst_crs=TARGET_CRS,
                      resampling=Resampling.nearest, dst_nodata=0)
        ok = (clr == 1) & aoi & ~filled
        with rasterio.open(s_path) as s:
            bands = []
            for b in range(1, 5):
                tmp[:] = 0
                reproject(rasterio.band(s, b), tmp, dst_transform=tr, dst_crs=TARGET_CRS,
                          resampling=Resampling.bilinear, src_nodata=0, dst_nodata=0)
                bands.append(tmp.copy())
        ok &= np.all(np.stack(bands) > 0, axis=0)
        for i in range(4):
            sr[i][ok] = np.clip(bands[i][ok], 0, 65535).astype(np.uint16)
        filled |= ok
    return sr, filled, len(pairs)


def ndwi_of(sr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    g = sr[1].astype(np.float32); n = sr[3].astype(np.float32)
    out = np.zeros(g.shape, dtype=np.float32)
    s = g + n
    m = valid & (s > 0)
    out[m] = (g[m] - n[m]) / s[m]
    return out


def tiles_for_registration(valid_ref, n=6, size=768):
    """Pick tiles with lots of valid pixels (banks give texture to lock onto)."""
    h, w = valid_ref.shape
    cands = []
    for y in range(0, h - size, size // 2):
        for x in range(0, w - size, size // 2):
            frac = valid_ref[y:y + size, x:x + size].mean()
            if frac > 0.35:
                cands.append((frac, y, x))
    cands.sort(reverse=True)
    picked = []
    for _, y, x in cands:
        if all(abs(y - py) >= size or abs(x - px) >= size for py, px in picked):
            picked.append((y, x))
        if len(picked) == n:
            break
    return picked, size


def register(ref_nir, ref_valid, mov_nir, mov_valid):
    """P07: median sub-pixel shift over several tiles (masked phase correlation)."""
    tiles, size = tiles_for_registration(ref_valid & mov_valid)
    shifts = []
    for y, x in tiles:
        r = ref_nir[y:y + size, x:x + size]; m = mov_nir[y:y + size, x:x + size]
        rv = ref_valid[y:y + size, x:x + size]; mv = mov_valid[y:y + size, x:x + size]
        try:
            sh = phase_cross_correlation(r, m, reference_mask=rv, moving_mask=mv,
                                         overlap_ratio=0.5)
            sh = sh[0] if isinstance(sh, tuple) else sh
            shifts.append(np.asarray(sh, dtype=float))
        except Exception:
            continue
    if not shifts:
        return np.zeros(2), 0
    s = np.median(np.stack(shifts), axis=0)
    if np.hypot(*s) > MAX_SHIFT_PX:
        return np.zeros(2), len(shifts)
    return s, len(shifts)


def main() -> None:
    dates = [d["date"] for d in read_json(OUT / "selected_dates.json")]
    dates = [d for d in dates if (RAW / d).exists()]
    tr, hw, aoi = grid()
    print(f"grid {hw[1]}x{hw[0]} px @ {PIXEL_M} m, river area {aoi.sum() * PIXEL_M**2 / 1e6:.2f} km2, dates: {len(dates)}")

    # pass 1: mosaics; keep NIR for registration
    info = {}
    for d in dates:
        sr, valid, n = mosaic_date(d, tr, hw, aoi)
        info[d] = {"scenes": n, "clear_pct": round(100 * valid.sum() / aoi.sum(), 1)}
        np.save(WORK / f"_{d}_sr.npy", sr); np.save(WORK / f"_{d}_valid.npy", valid)
        print(f"  {d}: {n} scenes, clear river {info[d]['clear_pct']}%")
        del sr, valid

    ref = max(dates, key=lambda d: info[d]["clear_pct"])
    ref_sr = np.load(WORK / f"_{ref}_sr.npy"); ref_valid = np.load(WORK / f"_{ref}_valid.npy")
    ref_nir = ref_sr[3].astype(np.float32)
    print(f"reference date for alignment: {ref}")

    water_count = np.zeros(hw, dtype=np.uint8)
    clear_count = np.zeros(hw, dtype=np.uint8)
    for d in dates:
        sr = np.load(WORK / f"_{d}_sr.npy"); valid = np.load(WORK / f"_{d}_valid.npy")
        if d != ref:
            s, ntiles = register(ref_nir, ref_valid, sr[3].astype(np.float32), valid)
            if np.any(s != 0):
                sr = np.stack([ndi.shift(b.astype(np.float32), s, order=1, mode="constant", cval=0) for b in sr]).astype(np.uint16)
                valid = ndi.shift(valid.astype(np.uint8), np.round(s), order=0, mode="constant", cval=0).astype(bool)
                valid &= np.all(sr > 0, axis=0)
            info[d]["shift_px"] = [round(float(v), 2) for v in s]; info[d]["reg_tiles"] = ntiles
        else:
            info[d]["shift_px"] = [0.0, 0.0]; info[d]["reg_tiles"] = 0
        nd = ndwi_of(sr, valid)
        t = float(threshold_otsu(nd[valid])) if valid.sum() > 1000 else 0.0
        water = valid & (nd > t)
        water_count += water.astype(np.uint8); clear_count += valid.astype(np.uint8)
        info[d]["ndwi_threshold"] = round(t, 3)
        info[d]["water_km2"] = round(water.sum() * PIXEL_M**2 / 1e6, 2)
        with rasterio.open(WORK / f"{d}_sr.tif", "w", **profile(tr, hw, 4, "uint16")) as o:
            o.write(sr)
        with rasterio.open(WORK / f"{d}_clear.tif", "w", **profile(tr, hw, 1, "uint8")) as o:
            o.write(valid.astype(np.uint8), 1)
        with rasterio.open(WORK / f"{d}_ndwi.tif", "w", **profile(tr, hw, 1, "int16", nodata=-32768)) as o:
            o.write(np.where(valid, np.round(nd * 10000), -32768).astype(np.int16), 1)
        print(f"  {d}: shift {info[d]['shift_px']} px, NDWI threshold {t:.3f}, water {info[d]['water_km2']} km2")
        (WORK / f"_{d}_sr.npy").unlink(); (WORK / f"_{d}_valid.npy").unlink()
        del sr, valid, nd

    freq = np.where(clear_count > 0, water_count / np.maximum(clear_count, 1), 0)
    channel = (freq >= CHANNEL_MIN_FREQ) & (clear_count >= 2)
    channel = binary_opening(channel, disk(2))                  # cut thin canals/bank slivers
    channel = remove_small_objects(channel, min_size=20000)     # keep river branches only
    channel = remove_small_holes(channel, area_threshold=BOAT_HOLE_PX)  # boats become part of channel
    with rasterio.open(WORK / "channel.tif", "w", **profile(tr, hw, 1, "uint8")) as o:
        o.write(channel.astype(np.uint8), 1)
    with rasterio.open(WORK / "clear_count.tif", "w", **profile(tr, hw, 1, "uint8")) as o:
        o.write(clear_count, 1)

    report = {"reference_date": ref, "grid": {"crs": TARGET_CRS, "pixel_m": PIXEL_M, "width": hw[1], "height": hw[0]},
              "river_area_km2": round(aoi.sum() * PIXEL_M**2 / 1e6, 2),
              "channel_km2": round(channel.sum() * PIXEL_M**2 / 1e6, 2),
              "dates": info}
    write_json(OUT / "preprocess_report.json", report)
    print(f"channel {report['channel_km2']} km2 -> data/work/channel.tif; report -> outputs/preprocess_report.json")


if __name__ == "__main__":
    main()
