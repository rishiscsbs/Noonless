# Noonless

A walking router that balances distance against sun exposure.

**Core question:** How much extra walking buys how much less sun, and how does that change by hour and season?

---

## 0. Rules for Claude Code (read first)

- The owner is new to geospatial work and knows basic Python.
- Goal: a full working experimental model, end to end. Build all stages in order without waiting between them.
- Test each stage before starting the next. After each stage, explain what it does in 3 simple lines.
- Commit after each working stage. Ask the owner once before pushing. Ask before deleting anything.
- If a data source needs an account or fails, say so and use a clearly labelled fallback.
- At the end, show how to run it and what is still weak.
- Never invent data. If a download fails, say so and explain the options.
- Keep secrets and large data files out of Git.

## 1. Setup facts

| Item | Value |
| --- | --- |
| OS / shell | Windows, PowerShell |
| Language | Python 3, in a `.venv` virtual environment |
| Study area | Any place. `config.yaml` takes a centre point and a radius. Test patch: T. Nagar, Chennai, 500 m wide, then 1 km and 2 km |
| Time zone | Found from the centre point (`timezone: auto`), or set in `config.yaml` |
| Metric coordinate system | The UTM zone of the centre point, picked automatically (`crs: auto`). Chennai = EPSG:32644 |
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
| 1 | Setup | `.venv`, folders, `config.yaml`, `.gitignore`, `requirements.txt` | Config loads for any centre point |
| 2 | Streets | Download the walk network and save it | Street map of the area is plotted |
| 3 | Heights | Load building and tree heights, clip to the area, convert to the area's UTM zone on a 1 m grid | Both layers line up with the streets |
| 4 | Sun | Get elevation and azimuth with pvlib | Table of sun angles for one day |
| 5 | Shadows | Step from each cell toward the sun; the cell is shaded if something tall enough blocks the ray | Shadow maps for 9 am, noon, 4 pm |
| 6 | Scores | Sample each street every 2 m; sun share = sunny points / all points | Every street has a score |
| 7 | Routing | Dijkstra with the cost below | Shortest and shade-first routes differ sensibly |
| 8 | Web map | Small local server: click start and end, choose date, time and `a` | A new user can get both routes |
| 9 | Experiments | 100 random trips, several `a`, 9 am / noon / 4 pm, 21 Mar / Jun / Sep / Dec | Trade-off curves |
| 10 | Validation | Compare predictions with photos | 60 checks and an accuracy figure |
| 11 | Report | Results and limits | Report and demo ready |

## 6. Formulas

- Shadow length on flat ground: `height / tan(elevation)`
- Shadow direction: `azimuth + 180Â°`
- Edge cost: `length * (1 + a * sun_share)`, where `sun_share` is 0 to 1 and `a >= 0`

Cells under tree canopy count as shaded. Building footprints are not walkable ground.

## 7. Validation

- Choose 20 spots, mixed: near buildings, under trees, open road.
- Photograph each at 3 times on clear days. Record spot, date, time, and "sun" or "shade".
- Report percent matching, compared with a simple "all sunny" guess.
- For each miss, note the likely cause: building, tree, or other.
- Extra test: change building heights by Â±30% and see if the best route changes.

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
- [x] Stage 1: Python setup
- [ ] Stages 2 to 9
- [ ] Stages 10 to 11 (validation with photos, report)
