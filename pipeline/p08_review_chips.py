"""P13 (part 1): Cut image chips around a random sample of detections for a visual check.

Each chip is a true-colour crop (192 m x 192 m) from the PlanetScope surface
reflectance of that date, contrast-stretched, with a ring around the detection.
Chips are numbered and laid out on contact sheets so a reviewer (person or
image model) can mark each one "boat" / "not boat" / "unclear".

Chips are Planet imagery, so they stay local (review/chips/ is gitignored).
The sample list (review/sample.json) holds only IDs and positions.
"""

from __future__ import annotations

import argparse
import random

import numpy as np
import rasterio
from PIL import Image, ImageDraw, ImageFont

from common import OUT, ROOT, read_json, write_json

REVIEW = ROOT / "review"
CHIPS = REVIEW / "chips"
HALF = 32          # px -> 64 px = 192 m
SCALE = 4          # 256 px on screen
GRID = (5, 4)      # columns x rows per sheet


def stretch(rgb: np.ndarray) -> np.ndarray:
    out = np.zeros_like(rgb, dtype=np.uint8)
    for i in range(3):
        b = rgb[i].astype(np.float32)
        v = b[b > 0]
        if v.size < 10:
            continue
        lo, hi = np.percentile(v, 2), np.percentile(v, 98)
        out[i] = np.clip((b - lo) / max(hi - lo, 1) * 255, 0, 255).astype(np.uint8)
    return np.transpose(out, (1, 2, 0))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=120)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    # only mid-river detections are used on the map, so only those are checked
    dets = [f for f in read_json(OUT / "detections.geojson")["features"] if not f["properties"]["at_bank"]]
    # detection -> hotspot membership, written by p07
    member = read_json(OUT / "detection_hotspot.json")

    rnd = random.Random(args.seed)
    hs_dets = [f for f in dets if member.get(f["properties"]["id"])]
    other = [f for f in dets if not member.get(f["properties"]["id"])]
    n_hs = min(len(hs_dets), args.n // 2)
    sample = rnd.sample(hs_dets, n_hs) + rnd.sample(other, min(len(other), args.n - n_hs))
    rnd.shuffle(sample)

    CHIPS.mkdir(parents=True, exist_ok=True)
    srcs = {}
    rows = []
    for k, f in enumerate(sample, 1):
        p = f["properties"]
        if p["date"] not in srcs:
            srcs[p["date"]] = rasterio.open(ROOT / "data" / "work" / f"{p['date']}_sr.tif")
        ds = srcs[p["date"]]
        r, c = ds.index(p["x"], p["y"])
        win = rasterio.windows.Window(c - HALF, r - HALF, 2 * HALF, 2 * HALF)
        arr = ds.read([3, 2, 1], window=win, boundless=True, fill_value=0)
        img = Image.fromarray(stretch(arr)).resize((2 * HALF * SCALE,) * 2, Image.Resampling.NEAREST)
        d = ImageDraw.Draw(img)
        cx = cy = HALF * SCALE
        rad = max(14, int(p["length_m"] / 3 * SCALE / 2) + 8)
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=(255, 230, 0), width=2)
        name = f"chip_{k:03d}.png"
        img.save(CHIPS / name)
        rows.append({"n": k, "chip": name, "id": p["id"], "date": p["date"], "hotspot": member.get(p["id"]),
                     "length_m": p["length_m"], "at_bank": p["at_bank"]})
    for ds in srcs.values():
        ds.close()

    # contact sheets
    cols, rws = GRID
    per = cols * rws
    font = ImageFont.load_default()
    sheets = []
    for s in range(0, len(rows), per):
        group = rows[s:s + per]
        tile = 2 * HALF * SCALE
        sheet = Image.new("RGB", (cols * (tile + 8) + 8, rws * (tile + 26) + 8), (30, 30, 30))
        dr = ImageDraw.Draw(sheet)
        for i, row in enumerate(group):
            x = 8 + (i % cols) * (tile + 8); y = 8 + (i // cols) * (tile + 26)
            sheet.paste(Image.open(CHIPS / row["chip"]), (x, y + 18))
            dr.text((x, y + 2), f"#{row['n']}", fill=(255, 255, 255), font=font)
        name = f"sheet_{s // per + 1:02d}.png"
        sheet.save(CHIPS / name)
        sheets.append(name)
    write_json(REVIEW / "sample.json", {"chips": rows, "sheets": sheets, "chip_size_m": 2 * HALF * 3})
    print(f"{len(rows)} chips ({n_hs} from hotspots) on {len(sheets)} sheets -> review/chips/")


if __name__ == "__main__":
    main()

