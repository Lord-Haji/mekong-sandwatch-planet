# Mekong Sand Watch – PlanetScope boat hotspots (Tan Chau)

A public web map of places on the Mekong around Tan Chau, Vietnam (Tien River down to Tan Chau town, and the Hau River north of Chau Doc), where boats and sand barges keep gathering over the dry season. It's built from 3 m PlanetScope satellite images.

**What it is:** a map that shows *where boat activity keeps coming back*, ranked, with the evidence for each place.
**What it is not:** proof of mining, a sand-volume estimate, or a live alert system (Planet images reach us about 30 days late).

Global Software Engineering 2026, Team B. This is a clean rebuild (2026/12/10). The earlier Sentinel-1 prototype is not used.

## Open the web app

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
| P09–P10 | `p06_detect.py` | Finds boats on each date: small patches inside the channel that don't look like water, with a boat-like size and shape. |
| P11–P12 | `p07_hotspots.py` | Groups detections across dates into places, keeps places with boats on many clear dates, ranks them, and exports `webapp/data/data.js`. |
| P13 | `p08_review_chips.py` | Cuts numbered image chips around a random sample of detections for a visual check. |
| P14 | `p09_accuracy.py` | Turns the visual-check labels into precision numbers. |

Setup:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy scipy rasterio scikit-image scikit-learn shapely pyproj pillow requests
# Planet key: put PL_API_KEY=... in .env (never committed)
```

## Hotspot definition

Detections from all dates within 45 m of each other are treated as one place. A place becomes a **hotspot** when both of these hold:
- boats are seen there on at least **3 dates**
- boats are seen on at least **35% of the dates that spot was cloud-free**

The ranking score is `persistence × (1 + ln(average boats per visit))`.

Places with the same size and position on every date are flagged as **possible fixed structures** (pontoons, piers, fish cages), because they persist but may not be mining.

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

