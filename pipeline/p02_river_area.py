"""P02: Build the river study area from OpenStreetMap water polygons.

The Planet order is clipped to this polygon, so we only spend quota on the
river itself (plus a 75 m margin for barges moored at the bank).
"""

from __future__ import annotations

import json
import time

import requests
from shapely.geometry import LineString, Polygon, box, mapping, shape
from shapely.ops import polygonize, transform, unary_union
from pyproj import Transformer

from common import BBOX, DATA, OUT, RIVER_AREA, TARGET_CRS, write_json

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
MARGIN_M = 75
MIN_PART_KM2 = 0.5   # drop ponds/canals; keep river branches


def fetch_osm_water() -> dict:
    b = f"{BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']}"
    q = f"""
    [out:json][timeout:120];
    (
      way["natural"="water"]["water"="river"]({b});
      relation["natural"="water"]["water"="river"]({b});
      way["waterway"="riverbank"]({b});
      relation["waterway"="riverbank"]({b});
    );
    out geom;
    """
    cache = DATA / "osm_water.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    last = None
    for url in OVERPASS:
        for attempt in range(3):
            try:
                r = requests.post(url, data={"data": q}, timeout=180,
                                  headers={"User-Agent": "river-area-builder/0.1"})
                r.raise_for_status()
                cache.write_text(r.text, encoding="utf-8")
                return r.json()
            except requests.RequestException as e:
                last = e; time.sleep(10 * (attempt + 1))
    raise SystemExit(f"Overpass failed: {last}")


def to_polygons(osm: dict) -> list[Polygon]:
    polys, lines = [], []
    for el in osm["elements"]:
        if el["type"] == "way" and "geometry" in el:
            pts = [(p["lon"], p["lat"]) for p in el["geometry"]]
            if len(pts) >= 4 and pts[0] == pts[-1]:
                polys.append(Polygon(pts))
            elif len(pts) >= 2:
                lines.append(LineString(pts))
        elif el["type"] == "relation":
            outer = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                     for m in el.get("members", []) if m.get("role") == "outer" and "geometry" in m]
            inner = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                     for m in el.get("members", []) if m.get("role") == "inner" and "geometry" in m]
            o = unary_union(list(polygonize(unary_union(outer)))) if outer else None
            if o is not None and not o.is_empty:
                if inner:
                    i = unary_union(list(polygonize(unary_union(inner))))
                    o = o.difference(i)
                polys.extend(getattr(o, "geoms", [o]))
    if lines:
        polys.extend(polygonize(unary_union(lines)))
    return [p.buffer(0) for p in polys if p.is_valid or p.buffer(0).is_valid]


def main() -> None:
    osm = fetch_osm_water()
    polys = to_polygons(osm)
    if not polys:
        raise SystemExit("No OSM river polygons found in the bbox")
    water = unary_union(polys).intersection(box(BBOX["west"], BBOX["south"], BBOX["east"], BBOX["north"]))

    fwd = Transformer.from_crs("EPSG:4326", TARGET_CRS, always_xy=True).transform
    inv = Transformer.from_crs(TARGET_CRS, "EPSG:4326", always_xy=True).transform
    w = transform(fwd, water)
    parts = [p for p in getattr(w, "geoms", [w]) if p.area / 1e6 >= MIN_PART_KM2]
    w = unary_union(parts)
    area = w.buffer(MARGIN_M).simplify(25).buffer(0)
    clip = box(*transform(fwd, box(BBOX["west"], BBOX["south"], BBOX["east"], BBOX["north"])).bounds)
    area = area.intersection(clip)

    print(f"OSM elements: {len(osm['elements'])}, kept river parts: {len(parts)}")
    print(f"River water area: {w.area/1e6:.2f} km2; order area with {MARGIN_M} m margin: {area.area/1e6:.2f} km2")
    out = transform(inv, area)
    write_json(RIVER_AREA, {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"name": "Tien and Hau rivers around Tan Chau (study area)",
                           "source": "OpenStreetMap contributors (ODbL), river polygons + 75 m margin",
                           "water_km2": round(w.area / 1e6, 2),
                           "area_km2": round(area.area / 1e6, 2)},
            "geometry": mapping(out),
        }],
    })
    print(f"Wrote {RIVER_AREA}")

    # named river parts (used to label hotspots by river)
    names = {"Sông Tiền": "Tien River", "Sông Hậu": "Hau River"}
    named = []
    for el in osm["elements"]:
        nm = names.get(el.get("tags", {}).get("name"))
        if not nm or el["type"] != "relation":
            continue
        ps = to_polygons({"elements": [el]})
        if ps:
            g = unary_union(ps).intersection(out.buffer(0.002))
            if not g.is_empty:
                named.append({"type": "Feature", "properties": {"river": nm}, "geometry": mapping(g.simplify(0.0002))})
    write_json(OUT / "rivers_named.geojson", {"type": "FeatureCollection", "features": named})
    print(f"Wrote outputs/rivers_named.geojson ({', '.join(f['properties']['river'] for f in named)})")


if __name__ == "__main__":
    main()



