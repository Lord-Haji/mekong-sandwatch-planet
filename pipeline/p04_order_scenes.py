"""P04: Pick the clearest dates and order PlanetScope surface reflectance + cloud mask.

- Product: analytic_sr_udm2 (4-band surface reflectance + UDM2 cloud mask)
- Tools: clip to the river area (saves quota), harmonize to Sentinel-2 (makes
  older Dove and newer SuperDove sensors comparable)
- Downloads to data/raw/<date>/ (local only; Planet licence forbids redistribution)

Usage:
  python p04_order_scenes.py --quota          # show quota only
  python p04_order_scenes.py --dry-run        # show what would be ordered
  python p04_order_scenes.py                  # order + download (resumable)
"""

from __future__ import annotations

import argparse
from datetime import date
import time
from pathlib import Path

import requests
from pyproj import Transformer
from shapely.geometry import mapping, shape
from shapely.ops import transform

from common import OUT, RAW, RIVER_AREA, TARGET_CRS, planet_headers, read_json, write_json

ORDERS = "https://api.planet.com/compute/ops/orders/v2"
STATE = OUT / "orders.json"


def quota() -> dict | None:
    url = "https://api.planet.com/auth/v1/experimental/public/my/subscriptions"
    r = requests.get(url, headers=planet_headers(), timeout=60)
    if not r.ok:
        print(f"quota endpoint: HTTP {r.status_code}")
        return None
    subs = r.json()
    for s in subs if isinstance(subs, list) else [subs]:
        q = {k: s.get(k) for k in ("plan", "quota_sqkm", "quota_used", "quota_reset_at", "quota_style", "datadrop_anchor_date")}
        name = (s.get("plan") or {}).get("name") if isinstance(s.get("plan"), dict) else s.get("plan")
        print(f"subscription: {name} | quota {q['quota_sqkm']} km2 | used {q['quota_used']} | resets {q['quota_reset_at']}")
    return subs


def charged_km2(scene_ids: list[str], aoi) -> float:
    """Quota is charged on each scene's clipped area, so overlaps count twice."""
    fwd = Transformer.from_crs("EPSG:4326", TARGET_CRS, always_xy=True).transform
    a = transform(fwd, aoi)
    total = 0.0
    for sid in scene_ids:
        it = requests.get(f"https://api.planet.com/data/v1/item-types/PSScene/items/{sid}",
                          headers=planet_headers(), timeout=60).json()
        total += transform(fwd, shape(it["geometry"])).intersection(a).area / 1e6
    return total


def select_dates(min_clear: float, min_cover: float, max_dates: int, budget: float, aoi) -> list[dict]:
    """Spread picks across the season: split it into equal time bins and take the
    clearest, cheapest date in each bin while the quota budget allows."""
    cat = read_json(OUT / "scene_catalog.json")["dates"]
    good = [d for d in cat if (d["clear_pct"] or 0) >= min_clear and d["cover_pct"] >= min_cover]
    for d in good:
        d["charged_km2"] = round(charged_km2(d["scene_ids"], aoi), 1)
    t0 = date.fromisoformat(good[0]["date"]); t1 = date.fromisoformat(good[-1]["date"])
    span = (t1 - t0).days + 1
    bins: dict[int, list[dict]] = {}
    for d in good:
        b = min(max_dates - 1, (date.fromisoformat(d["date"]) - t0).days * max_dates // span)
        bins.setdefault(b, []).append(d)
    picks, spent = [], 0.0
    for b in sorted(bins):
        best = sorted(bins[b], key=lambda d: (d["charged_km2"] - 0.5 * (d["clear_pct"] or 0)))[0]
        if spent + best["charged_km2"] <= budget:
            picks.append(best); spent += best["charged_km2"]
    return sorted(picks, key=lambda d: d["date"])


def river_aoi():
    g = shape(read_json(RIVER_AREA)["features"][0]["geometry"])
    tol = 0.0001
    while sum(len(p.exterior.coords) + sum(len(i.coords) for i in p.interiors)
              for p in getattr(g, "geoms", [g])) > 1000:
        g = g.simplify(tol).buffer(0); tol *= 2
    return g


def place_order(date: str, item_ids: list[str], aoi) -> str:
    body = {
        "name": f"tanchau_{date}",
        "products": [{"item_ids": item_ids, "item_type": "PSScene", "product_bundle": "analytic_sr_udm2"}],
        "tools": [{"clip": {"aoi": mapping(aoi)}}, {"harmonize": {"target_sensor": "Sentinel-2"}}],
    }
    r = requests.post(ORDERS, json=body, headers=planet_headers(), timeout=120)
    if not r.ok:
        raise RuntimeError(f"order {date} failed: HTTP {r.status_code} {r.text[:500]}")
    return r.json()["id"]


def download_order(order_id: str, dest: Path) -> int:
    o = requests.get(f"{ORDERS}/{order_id}", headers=planet_headers(), timeout=60).json()
    n = 0
    for res in o["_links"].get("results", []):
        name = Path(res["name"]).name
        if not name.endswith((".tif", ".json", ".xml")) or name == "manifest.json":
            continue
        out = dest / name
        if out.exists() and out.stat().st_size > 0:
            n += 1; continue
        dest.mkdir(parents=True, exist_ok=True)
        with requests.get(res["location"], stream=True, timeout=600) as r:
            r.raise_for_status()
            tmp = out.with_suffix(out.suffix + ".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            tmp.replace(out)
        n += 1
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quota", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--min-clear", type=float, default=84)
    ap.add_argument("--min-cover", type=float, default=95)
    ap.add_argument("--max-dates", type=int, default=9, help="number of time bins across the season")
    ap.add_argument("--budget", type=float, default=490, help="max quota km2 to spend")
    args = ap.parse_args()

    quota()
    if args.quota:
        return

    aoi = river_aoi()
    dates = select_dates(args.min_clear, args.min_cover, args.max_dates, args.budget, aoi)
    print(f"Selected {len(dates)} dates; quota cost {sum(d['charged_km2'] for d in dates):.0f} km2 (budget {args.budget})")
    for d in dates:
        print(f"  {d['date']}  scenes={len(d['scene_ids'])}  clear~{d['clear_pct']}%  cover={d['cover_pct']}%  cost={d['charged_km2']} km2")
    write_json(OUT / "selected_dates.json", dates)
    if args.dry_run:
        return

    state = read_json(STATE) if STATE.exists() else {}
    for d in dates:
        if d["date"] not in state:
            state[d["date"]] = {"order_id": place_order(d["date"], d["scene_ids"], aoi), "state": "queued"}
            write_json(STATE, state)
            print(f"ordered {d['date']} -> {state[d['date']]['order_id']}")
            time.sleep(1)

    while True:
        pending = 0
        for date, s in state.items():
            if s["state"] == "downloaded":
                continue
            o = requests.get(f"{ORDERS}/{s['order_id']}", headers=planet_headers(), timeout=60).json()
            s["state"] = o["state"]
            if o["state"] in ("success", "partial"):
                n = download_order(s["order_id"], RAW / date)
                s["state"] = "downloaded"; s["files"] = n
                print(f"downloaded {date}: {n} files")
            elif o["state"] in ("failed", "cancelled"):
                print(f"order {date} {o['state']}: {o.get('error_hints') or o.get('last_message')}")
            else:
                pending += 1
            write_json(STATE, state)
        if not pending:
            break
        print(f"{pending} order(s) still processing...", flush=True)
        time.sleep(30)
    print("All orders finished.")


if __name__ == "__main__":
    main()


