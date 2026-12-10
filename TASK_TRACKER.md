# Task Tracker – Mekong Sand Watch (PlanetScope rebuild)

Fresh start on 2026/12/10. Old Sentinel-1 pipeline and results are set aside.
Goal: a public web map of places on the Mekong around Tan Chau (Tien and Hau rivers) where boats and sand barges keep gathering, built from 3 m PlanetScope images.

**Status key:** Done · In progress · Not started

## M0 – Setup

| ID | Task | What it means (simple words) | Status | Output |
|---|---|---|---|---|
| P01 | Fresh repo and tracker | Start a clean project so old results don't mix in. | Done | This repo, `TASK_TRACKER.md` |

## M1 – Data

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P02 | Define the river area | Draw the river outline from OpenStreetMap, plus a 75 m margin for boats at the bank. We only download this area, to save Planet quota. | Done | `outputs/river_area.geojson` (36.1 km² water, 49.3 km² with margin) |
| P03 | Find clear scenes | Search Planet's archive for dry-season days (Nov 2025 – Apr 2026) where the river is covered and mostly cloud-free. | Done | `outputs/scene_catalog.json` (55 dates with ≥90% cover) |
| P04 | Order and download scenes | Order 4-band surface reflectance (red, green, blue, near-infrared) plus the cloud mask, clipped to the river. Quota left was only ~530 km², so we took 8 clear dates spread over the season (436 km²). | Done | `outputs/orders.json`, `data/raw/` (local only) |

## M2 – Preprocessing (team task T17)

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P05 | Remove cloud, haze and shadow | Use Planet's cloud mask (UDM2) to blank out pixels we can't trust. UDM2 missed small clouds over water, so an extra check removes white cloud patches and the strip where their shadows fall (from the sun's direction). | Done | `pipeline/p05_preprocess.py`, `pipeline/p06_detect.py` (river 77–100% clear per date) |
| P06 | One shared grid | Put every date on the same 3 m map grid (UTM 48N) so pixels line up. | Done | `data/work/*_sr.tif` (local only) |
| P07 | Line up the dates | Correct small position shifts between dates so a parked barge stays on the same spot. | Done | Shifts were 0–1 pixel (0–3 m) |
| P08 | Water mask | Use the water index (green vs near-infrared) to find open water on each date; water on at least half the dates = river channel. | Done | `data/work/channel.tif` (33.31 km²) |

## M3 – Detection and hotspots

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P09 | Find boats on each date | Boats show up as small objects brighter or less water-like than the water around them (~150 m). The water average is worked out without the boats in it, otherwise busy anchorages create fake "dark" boats in between. | Done | `outputs/detections.geojson` (8,239 objects, 3,274 mid-river) |
| P10 | Filter out junk | Keep objects of at least 90 m². Skip the outer 12 m of the river; objects within 30 m of the bank are kept aside (bank edges and moored boats look alike at 3 m). Dark-only patches are ignored (cloud shadows, current lines). | Done | |
| P11 | Group into hotspots | Split the river into 150 m cells. A hotspot cell has boats on at least 60% of its clear dates and at least 3 times the river's average boat density (so busy shipping lanes don't count). Touching cells form zones; big zones are split at their busiest points. | Done | `outputs/hotspots.geojson`, `outputs/hotspots.csv` (13 zones) |
| P12 | Rank hotspots | Rank by how often and how many boats are there. Hotspots near the Vinh Xuong border checkpoint and ferry get a note (boats may be waiting for clearance). | Done | 8 of 13 hotspots are near the checkpoint |

## M4 – Checking

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P13 | Visual check | Look at 120 image chips of detections and mark boat / not boat / unclear. Done twice, independently: by Claude and by Gemini (through the `agy` CLI). | Done | `review/labels_claude.json`, `review/labels_gemini.json` (chips stay local) |
| P14 | Measure accuracy | Report what share of detections are really boats. | Done | 88% overall, 96% inside hotspots, 79% outside; reviewers agree on 99% (`outputs/review_results.json`) |
| P14b | Team check | A team member checks the same chips, because both reviewers so far are AI models. | Not started | |

## M5 – Web app

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P15 | Build the map | Map with ranked hotspot list, zone outlines, month and river filters, per-date chart, detail panel, and downloads. No Planet images are shown. | Done | `webapp/` |
| P16 | Test the app | Check that data loads, filters work, and no Planet imagery is included. | Done | Tested in the browser: no console errors, filters and detail panel work, only derived data in `webapp/` |

## M6 – Documentation

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P17 | Docs and data description | README, method, data description and limits, so the team and teacher can follow and rerun it. | Done | `README.md`, Method & limits tab |
| P18 | Polish and publish | Design and wording pass on the web app, repo made public without local AI-tool files, web app put on GitHub Pages. | Done | https://gse-team5.github.io/mekong-sandwatch-planet/ |

## Next

- Add the Tien reach east of Tan Chau (towards Hong Ngu) when the Planet quota resets.
- More dates (we used 8 of 55 available) to firm up the hotspots, also quota-limited.
- Team check of the review chips (P14b) and a look at the top hotspots on Google Maps / Sentinel-2.

## Log

- 2026/12/10 – Started fresh repo. River area built from OpenStreetMap (P02). Archive search found 55 usable dates (P03). Planet quota: 2,468.63 of 3,000 km² already used this month, so 8 dates were ordered (P04). Weekly report No. 6 written. Private GitHub repo created (Lord-Haji/mekong-sandwatch-planet).
- 2026/12/10 – Found that the study box (taken from the old project) covers the Tien River from the north down to Tan Chau town plus the Hau River north of Chau Doc, but cuts off the wide Tien reach east of Tan Chau (towards Hong Ngu). Kept for v1 because orders were already placed and quota is nearly used up; hotspots are now labelled by river. Add the eastern reach after the quota resets.
- 2026/12/10 – Tested detection on 22 Jan. First version caught lots of riverbank noise; fixed by skipping the bank strip and comparing pixels with nearby water instead of one river-wide value.
- 2026/12/10 – All 8 dates downloaded and preprocessed. Found clouds that Planet's mask missed on 23 Mar; added a cloud and sun-direction shadow check. A first rule also masked bright side channels and boat clusters, so it was made stricter (white in blue and near-infrared, at least 45 m wide).
- 2026/12/10 – First visual check gave only ~65% precision: most false detections were "dark" water between bright boats, caused by the boats raising the local water average. Fixed with a two-pass water average and by ignoring dark-only patches. Second check: 88% precision.
- 2026/12/10 – First hotspot method (linking nearby points) chained a 2 km busy reach into one blob, so switched to 150 m cells with a density rule. 20 Feb (3 days after Tết) has far fewer boats, which fits the holiday.
- 2026/12/10 – OpenStreetMap shows the Vinh Xuong river border checkpoint and ferry 1.5–3 km north of the top hotspots, so those may partly be boats waiting for border clearance. Marked on the map. Weekly report No. 7 written (replaces No. 6 in Downloads).
- 2026/12/10 – Design pass on the web app: one summary sentence instead of four number boxes, self-hosted Public Sans font, rank labels that no longer overlap, hotspot details replace the list on phones, plain-language edit of all texts. Repo made public (local `.claude/` and tool files ignored) and the web app published on GitHub Pages (P18).
- 2026/12/10 – Moved the repo from a personal account to the team organization: https://github.com/GSE-Team5/mekong-sandwatch-planet. Web map now at https://gse-team5.github.io/mekong-sandwatch-planet/. Architecture draft added to the team Drive (TeamDocs).
