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
| P04 | Order and download scenes | Order 4-band surface reflectance (red, green, blue, near-infrared) plus the cloud mask, clipped to the river. Quota left was only ~530 km², so we take 8 clear dates spread over the season (436 km²). | In progress | `outputs/selected_dates.json`, `data/raw/` (local only) |

## M2 – Preprocessing (team task T17)

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P05 | Remove cloud, haze and shadow | Use Planet's cloud mask (UDM2) to blank out pixels we can't trust. | Not started | |
| P06 | One shared grid | Put every date on the same 3 m map grid (UTM 48N) so pixels line up. | Not started | |
| P07 | Line up the dates | Correct small position shifts between dates so a parked barge stays on the same spot. | Not started | |
| P08 | Water mask | Use the water index (green vs near-infrared) to find open water on each date. | Not started | |

## M3 – Detection and hotspots

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P09 | Find boats on each date | Boats show up as small "not water" objects inside the river. | Not started | |
| P10 | Filter out junk | Keep objects with boat-like size and shape; drop riverbank pieces and noise. | Not started | |
| P11 | Group into hotspots | Spots where boats appear on many dates become hotspots. | Not started | |
| P12 | Rank hotspots | Rank by how often and how many boats are there. | Not started | |

## M4 – Checking

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P13 | Visual check | Look at image chips of detections (with an image-model helper) and mark boat / not boat. | Not started | |
| P14 | Measure accuracy | Report what share of detections are really boats. | Not started | |

## M5 – Web app

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P15 | Build the map | Map with ranked hotspot list, month and area filters, detail panel, and downloads. No Planet images are shown. | Not started | `webapp/` |
| P16 | Test the app | Check that data loads, filters work, and no Planet imagery is included. | Not started | |

## M6 – Documentation

| ID | Task | What it means | Status | Output |
|---|---|---|---|---|
| P17 | Docs and data description | README, method, data description and limits, so the team and teacher can follow and rerun it. | Not started | `README.md` |

## Log

- 2026/12/10 – Started fresh repo. River area built from OpenStreetMap (P02). Archive search found 55 usable dates (P03). Planet quota: 2,468.63 of 3,000 km² already used this month, so 8 dates were ordered (P04). Weekly report No. 6 written. Private GitHub repo created (Lord-Haji/mekong-sandwatch-planet).
- 2026/12/10 – Found that the study box (taken from the old project) covers the Tien River from the north down to Tan Chau town plus the Hau River north of Chau Doc, but cuts off the wide Tien reach east of Tan Chau (towards Hong Ngu). Kept for v1 because orders were already placed and quota is nearly used up; hotspots are now labelled by river. Add the eastern reach after the quota resets.


