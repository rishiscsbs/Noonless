# Noonless

A walking router that balances distance against sun exposure.

**Core question:** How much extra walking buys how much less sun, and how does that change by hour and season?

---

## 0. Rules for Claude Code (read first)

- The owner is new to geospatial work and knows basic Python.
- Build **one stage at a time**, and only the stage the owner asks for.
- Before coding a stage, explain the concept in simple English. Do not skip details.
- After each stage, show how to run and check it, then stop and wait.
- Ask before you commit, push, delete or add a new dependency.
- Never invent data. If a download fails, say so and explain the options.
- Keep secrets and large data files out of Git.

## 1. Setup facts

| Item | Value |
| --- | --- |
| OS / shell | Windows, PowerShell |
| Language | Python 3, in a `.venv` virtual environment |
| Study area | About 2 sq km in Chennai. Neighbourhood: **TO BE CHOSEN** (ask the owner) |
| Time zone | `Asia/Kolkata` |
| Metric coordinate system | EPSG:32644 (UTM zone 44N) |
| Repo | https://github.com/rishiscsbs/Noonless |

## 2. Requirements

### Must do
1. Take a start point, end point, date and time.
2. Show the shortest route and the shade-first route on a web map.
3. Show for each route: length (m), metres in sun, percent in shade, walking time.
4. Let the user change sun avoidance `a`.
5. Handle night (sun below the horizon): no sun penalty.
6. Report accuracy against field photos.
7. Plot extra distance against sun avoided, by hour and season.

### Quality
- Same input gives the same output.
- Cache downloaded data and computed shade so reruns are fast.
- Unit tests for sun position, shadow length and direction, street scoring and route cost.
- Keep the area in one config file, so it can be changed easily.
- Credit every data source and check its licence.

### Not in scope for now
Phone app, live navigation, slopes and terrain, cloud forecasting, the whole city.

## 3. Tools

`osmnx`, `networkx`, `geopandas`, `shapely`, `rasterio`, `numpy`, `pvlib`, `folium`, `matplotlib`, `pytest`

## 4. Data

| Data | Source | Note |
| --- | --- | --- |
| Streets | OpenStreetMap via OSMnx, `network_type="walk"` | |
| Building heights | Google Open Buildings 2.5D Temporal. Earth Engine: `GOOGLE/Research/open-buildings-temporal/v1` | Years 2016-2023, about 4 m real detail. Earth Engine needs an account; direct download from Google Cloud Storage is another option |
| Tree heights | Meta/WRI canopy height, version 2. `s3://dataforgood-fb-data/forests/v2/global/dinov3_global_chm_v2_ml3/` | No AWS account needed. Image dates vary |

## 5. Stages

| # | Stage | What it does | Done when |
| --- | --- | --- | --- |
| 1 | Streets | Download the walk network and save it | Street map of the area is plotted |
| 2 | Heights | Load building and tree heights, clip to the area, convert to EPSG:32644 on a 1 m grid | Both layers line up with the streets |
| 3 | Sun | Get elevation and azimuth with pvlib | Table of sun angles for one day |
| 4 | Shadows | Step from each cell toward the sun; the cell is shaded if something tall enough blocks the ray | Shadow maps for 9 am, noon, 4 pm |
| 5 | Scores | Sample each street every 2 m; sun share = sunny points / all points | Every street has a score |
| 6 | Routing | Dijkstra with the cost below | Shortest and shade-first routes differ sensibly |
| 7 | Web map | Folium map with time and `a` choices. Precompute shade for set hours. A click-to-route page may need a small local server: propose it first | A new user can get both routes |
| 8 | Validation | Compare predictions with photos | 60 checks and an accuracy figure |
| 9 | Experiments | 100 random trips, several `a`, 9 am / noon / 4 pm, 21 Mar / Jun / Sep / Dec | Trade-off curves |
| 10 | Report | Results and limits | Report and demo ready |

## 6. Formulas

- Shadow length on flat ground: `height / tan(elevation)`
- Shadow direction: `azimuth + 180°`
- Edge cost: `length * (1 + a * sun_share)`, where `sun_share` is 0 to 1 and `a >= 0`

Cells under tree canopy count as shaded. Building footprints are not walkable ground.

## 7. Validation

- Choose 20 spots, mixed: near buildings, under trees, open road.
- Photograph each at 3 times on clear days. Record spot, date, time, and "sun" or "shade".
- Report percent matching, compared with a simple "all sunny" guess.
- For each miss, note the likely cause: building, tree, or other.
- Extra test: change building heights by ±30% and see if the best route changes.

## 8. Known limits

- Flat ground and clear sky are assumed.
- Tree crowns are treated as solid, so tree shade may be wrong.
- Building heights are estimates and new buildings may be missing.
- A wide road drawn as one line may not match either footpath.
- The result measures sun exposure, not temperature or health risk.

## 9. Stretch goals

Best departure time, streets that most need trees, satellite surface heat.

## 10. Folder layout

```
src/        code
tests/      unit tests
data/       downloads (not in Git)
outputs/    maps and graphs (not in Git)
notebooks/  experiments
config.yaml study area and settings
```

## Progress

- [x] GitHub connected
- [ ] Python setup
- [ ] Stages 1 to 10
