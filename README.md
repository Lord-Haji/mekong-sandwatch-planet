# Mekong Sand Watch – PlanetScope boat hotspots (Tan Chau)

A public web map of places on the Mekong around Tan Chau, Vietnam (Tien River down to Tan Chau town, and the Hau River north of Chau Doc), where boats and sand barges keep gathering over the dry season. It's built from 3 m PlanetScope satellite images.

**What it is:** a map that shows *where boat activity keeps coming back*, ranked, with the evidence for each place.
**What it is not:** proof of mining, a sand-volume estimate, or a live alert system (Planet images reach us about 30 days late).

Global Software Engineering 2026, Team B. This is a clean rebuild (2026/12/10). The earlier Sentinel-1 prototype is not used.

## Open the web app

Live: https://lord-haji.github.io/mekong-sandwatch-planet/ (rebuilt from `webapp/` by `.github/workflows/pages.yml` on every push to `main`).

To run it locally:

```powershell
.\.venv\Scripts\python.exe -m http.server 8765 --directory webapp
```

Then go to http://localhost:8765. You can also open `webapp/index.html` directly in a browser, since the data is a plain script file.

## Pipeline

Each step is one script in `pipeline/`. Run them in order with the project's Python (`.venv`). The step IDs match [TASK_TRACKER.md](TASK_TRACKER.md).

| Step | Script | What it does |
|---|---|---|
| P02 | `p02_river_area.py` | River outline from OpenStreetMap, plus a 75 m margin. Images are clipped to this area to save quota. |
| P03 | `p03_search_scenes.py` | Searches Planet's archive for dry-season dates that cover the river and are mostly cloud-free. |
| P04 | `p04_order_scenes.py` | Picks the clearest dates within the quota budget, spread over the season. Orders 4-band surface reflectance + UDM2 cloud mask (clipped, harmonized to Sentinel-2) and downloads them. |
| P05–P08 | `p05_preprocess.py` | Cloud/haze/shadow masking (UDM2), one shared 3 m UTM 48N grid, aligning the dates (phase correlation), water index (NDWI) and water mask, river channel. |
| P05, P09–P10 | `p06_detect.py` | Extra cloud and sun-direction shadow check (UDM2 misses small clouds over water). Finds boats on each date: patches of at least 90 m² that are brighter or less water-like than the open water around them (two-pass local average, so boats don't distort it). |
| P11–P12 | `p07_hotspots.py` | 150 m cells, persistence and density rules, zones split at their busiest points, ranking, notes for zones near the Vinh Xuong border checkpoint and ferry. Exports `webapp/data/data.js`. |
| P13 | `p08_review_chips.py` | Cuts numbered image chips around a random sample of mid-river detections for a visual check. |
| P13 | `p08b_agy_review.py` | Second, independent labelling of the same chips by a Gemini model through the `agy` CLI. |
| P14 | `p09_accuracy.py` | Turns the labels into precision numbers and reviewer agreement. |

Setup:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy scipy rasterio scikit-image scikit-learn shapely pyproj pillow requests
# Planet key: put PL_API_KEY=... in .env (never committed)
```

## Hotspot definition

The river channel is split into **150 m × 150 m cells**. A cell is a hotspot cell when all of these hold:
- boats are seen in it on at least **3 dates**
- boats are seen on at least **60% of the dates it was cloud-free**
- on average it has at least **3× the boat density of a typical cell** of the river (so busy shipping lanes, where boats only pass through, don't count)

Touching hotspot cells form a zone; large zones are split at density peaks at least ~450 m apart. The ranking score is `persistence × (1 + ln(average boats per clear date))`.

Only mid-river detections are used: objects within 30 m of the bank are left out, because at 3 m moored boats and bank edges look alike.

Places with the same size and position on every date are flagged as **possible fixed structures** (pontoons, piers, fish cages), because they persist but may not be mining.

## Results (v1, 8 dates, 15 Nov 2025 – 6 Apr 2026)

- 33.31 km² of river channel watched; 3,274 mid-river boat sightings.
- **13 hotspot zones**, all but one on the Tien River. The top three (about 0.8–1.1 km² each, 39–56 boats per date, seen on every clear date) lie in the wide reach just south of the Cambodian border.
- **Caution:** 8 of the 13 zones, including the top 7, are within 3.5 km of the Vinh Xuong river border checkpoint and ferry (positions from OpenStreetMap). Some of these boats may be cargo boats waiting for border clearance rather than sand barges. The map marks them.
- 20 Feb 2026 (three days after Tết) has far fewer boats than any other date.
- **Visual check:** 120 random mid-river detections, labelled by Claude and independently by Gemini (both AI models): 88% are boats (96% inside hotspots, 79% outside); the two agree on 99% of chips both could decide. This measures precision only, not missed boats. A check by a team member is still to do.

## Data and licence

- **PlanetScope imagery:** © Planet Labs PBC, used under the Education and Research programme. Raw images and image chips stay local (`data/`, `review/chips/` are gitignored). Only derived positions, counts and sizes are published.
- **River outline:** © OpenStreetMap contributors (ODbL).
- **Basemaps in the web app:** Esri gray canvas and World Imagery. These are only map backgrounds, not our data.

## Repository layout

```
pipeline/      step scripts (P02–P14)
outputs/       derived results, no imagery (river area, scene list, detections, hotspots, accuracy)
webapp/        the public map (index.html, app.js, style.css, data/data.js)
review/        visual-check sample list and labels (chips themselves are local only)
TASK_TRACKER.md  every step, in plain words, with status
```

