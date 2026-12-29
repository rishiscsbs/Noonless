"""Stage 3: building and tree heights on a 1 m grid.

A raster is a grid of square cells, like pixels in a photo. Here each cell is
1 m x 1 m and holds a height in metres. We build two rasters for the study area
(plus a margin, so shadows from just outside are counted):

- buildings: Google Open Buildings 2.5D Temporal (0.5 m cells, about 4 m real detail)
- trees:     Meta/WRI global canopy height v2 (about 1.2 m cells)

Both are Cloud-Optimised GeoTIFFs, so we read only the small window we need.
If a source fails, a clearly labelled fallback is used and recorded in sources.json.
"""

from __future__ import annotations

import json
import math
import re
import urllib.request
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import from_bounds

from .config import Area

OB_BUCKET = "https://storage.googleapis.com/open-buildings-temporal-data"
OB_LIST = "https://storage.googleapis.com/storage/v1/b/open-buildings-temporal-data/o"
CHM_BASE = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v2/global/dinov3_global_chm_v2_ml3"
PRESENCE_MIN = 0.5    # Open Buildings: cell counts as building when confidence >= 0.5
TREE_MIN_M = 3.0      # canopy lower than this is treated as bushes/noise, not shade
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
            "GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "2"}


@dataclass
class Grid:
    transform: rasterio.Affine
    shape: tuple[int, int]
    crs: str
    bounds: tuple[float, float, float, float]


def grid_for(area: Area) -> Grid:
    minx, miny, maxx, maxy = area.bounds_xy(area.margin_m)
    res = area.grid_m
    w, h = int(math.ceil((maxx - minx) / res)), int(math.ceil((maxy - miny) / res))
    return Grid(from_origin(minx, maxy, res, res), (h, w), area.crs, (minx, maxy - h * res, minx + w * res, maxy))


def _get_json(url: str):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)


# --------------------------------------------------------------------------- buildings
def _manifest_names(area: Area, year: int) -> list[str]:
    cache = area.cache_dir / "open_buildings_manifest_names.json"
    if cache.exists():
        names = json.loads(cache.read_text())
    else:
        names, token = [], None
        while True:
            url = f"{OB_LIST}?prefix=v1/manifests/&maxResults=1000&fields=items(name),nextPageToken"
            if token:
                url += f"&pageToken={token}"
            page = _get_json(url)
            names += [i["name"] for i in page.get("items", [])]
            token = page.get("nextPageToken")
            if not token:
                break
        cache.write_text(json.dumps(names))
    zone = area.epsg % 100
    hemi = area.epsg - zone
    zones = {hemi + z for z in (zone - 1, zone, zone + 1) if 1 <= z <= 60}
    pat = re.compile(r"v1/manifests/(\w+)_EPSG_(\d+)_(\d{4})_06_30\.json")
    keep = []
    for n in names:
        m = pat.fullmatch(n)
        if m and int(m.group(2)) in zones and int(m.group(3)) == year:
            keep.append(n)
    return keep


def _manifest(area: Area, name: str) -> dict:
    f = area.cache_dir / "open_buildings_manifests" / name.split("/")[-1]
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_bytes(urllib.request.urlopen(f"{OB_BUCKET}/{name}", timeout=120).read())
    return json.loads(f.read_text())


def _open_buildings_tiles(area: Area, grid: Grid, year: int) -> tuple[list[tuple[str, int]], list[dict]]:
    """Tiles (url, epsg) that overlap the grid, plus the manifests' imagery info."""
    tiles, info = [], []
    for name in _manifest_names(area, year):
        epsg = int(re.search(r"EPSG_(\d+)", name).group(1))
        tb = transform_bounds(grid.crs, f"EPSG:{epsg}", *grid.bounds)
        m = _manifest(area, name)
        for ts in m["tilesets"]:
            for s in ts["sources"]:
                t, dim = s["affineTransform"], s["dimensions"]
                x0, y1 = t["translateX"], t["translateY"]
                x1, y0 = x0 + dim["width"] * t["scaleX"], y1 + dim["height"] * t["scaleY"]
                if x0 < tb[2] and x1 > tb[0] and y0 < tb[3] and y1 > tb[1]:
                    uri = m["uriPrefix"] + s["uris"][0]
                    tiles.append((uri.replace("gs://", "https://storage.googleapis.com/"), epsg))
                    p = m.get("properties", {})
                    info.append({"tile": uri, "imagery_start": p.get("imagery_start_time_epoch_s"),
                                 "imagery_end": p.get("imagery_end_time_epoch_s")})
    return tiles, info


def _warp_window(url: str, bands: list[int], grid: Grid, resampling: Resampling,
                 src_nodata=None) -> np.ndarray:
    """Read only the needed window of a remote GeoTIFF and resample it onto our grid."""
    out = np.zeros((len(bands), *grid.shape), dtype=np.float32)
    with rasterio.Env(**GDAL_ENV), rasterio.open("/vsicurl/" + url) as ds:
        b = transform_bounds(grid.crs, ds.crs, *grid.bounds)
        pad = 4 * abs(ds.transform.a)
        win = from_bounds(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad, ds.transform)
        win = win.round_offsets().round_lengths().intersection(
            rasterio.windows.Window(0, 0, ds.width, ds.height))
        data = ds.read(bands, window=win).astype(np.float32)
        nodata = ds.nodata if src_nodata is None else src_nodata
        for i in range(len(bands)):
            reproject(data[i], out[i], src_transform=ds.window_transform(win), src_crs=ds.crs,
                      src_nodata=nodata, dst_transform=grid.transform, dst_crs=grid.crs,
                      dst_nodata=0, resampling=resampling)
    return out


def buildings_google(area: Area, grid: Grid) -> tuple[np.ndarray, dict]:
    year = int(area.raw["heights"]["buildings_year"])
    tiles, info = _open_buildings_tiles(area, grid, year)
    if not tiles:
        raise RuntimeError(f"No Google Open Buildings tile covers this area for {year}")
    height = np.zeros(grid.shape, np.float32)
    presence = np.zeros(grid.shape, np.float32)
    for url, _ in tiles:
        h = _warp_window(url, [2], grid, Resampling.max)[0]
        p = _warp_window(url, [3], grid, Resampling.average)[0]
        height, presence = np.maximum(height, h), np.maximum(presence, p)
    b = np.where(presence >= PRESENCE_MIN, height, 0.0).astype(np.float32)
    starts = [i["imagery_start"] for i in info if i["imagery_start"]]
    ends = [i["imagery_end"] for i in info if i["imagery_end"]]
    import datetime as dt

    fmt = lambda s: dt.datetime.fromtimestamp(s, dt.timezone.utc).date().isoformat()  # noqa: E731
    return b, {
        "source": "Google Open Buildings 2.5D Temporal v1 (building_height where building_presence >= 0.5)",
        "fallback": False, "year": year, "tiles": [t for t, _ in tiles],
        "imagery_window": [fmt(min(starts)), fmt(max(ends))] if starts else None,
        "licence": "CC BY 4.0 or ODbL 1.0 (user's choice). Cite: Sirko et al., High-Resolution Building and "
                   "Road Detection from Sentinel-2, 2023, arXiv:2310.11622. Contains Copernicus Sentinel-2 data",
    }


def buildings_osm(area: Area, grid: Grid) -> tuple[np.ndarray, dict]:
    """FALLBACK: OpenStreetMap footprints with a height or building:levels tag.

    Buildings without either tag are left out (no height is invented for them)."""
    import osmnx as ox
    from rasterio.features import rasterize

    west, south, east, north = transform_bounds(grid.crs, "EPSG:4326", *grid.bounds)
    gdf = ox.features_from_bbox((west, south, east, north), tags={"building": True})
    gdf = gdf[gdf.geometry.type.isin(["Polygon", "MultiPolygon"])].to_crs(grid.crs)

    def h(row):
        for key, mult in (("height", 1.0), ("building:levels", 3.0)):
            v = row.get(key)
            if isinstance(v, str):
                m = re.match(r"\s*([\d.]+)", v)
                if m:
                    return float(m.group(1)) * mult
        return None

    gdf["h"] = gdf.apply(h, axis=1)
    known = gdf[gdf["h"].notna()]
    arr = np.zeros(grid.shape, np.float32)
    if len(known):
        arr = rasterize(((g, v) for g, v in zip(known.geometry, known["h"])), out_shape=grid.shape,
                        transform=grid.transform, fill=0, dtype="float32", merge_alg=rasterio.enums.MergeAlg.replace)
    return arr, {
        "source": "FALLBACK: OpenStreetMap building footprints; height tag, or building:levels x 3 m",
        "fallback": True, "buildings_total": int(len(gdf)), "buildings_with_height": int(len(known)),
        "buildings_skipped_no_height": int(len(gdf) - len(known)),
        "licence": "ODbL 1.0; credit: (c) OpenStreetMap contributors",
    }


# --------------------------------------------------------------------------- trees
def _quadkey(tx: int, ty: int, z: int) -> str:
    q = ""
    for i in range(z, 0, -1):
        m = 1 << (i - 1)
        q += str((1 if tx & m else 0) + (2 if ty & m else 0))
    return q


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def canopy_quadkeys(west, south, east, north, z: int = 10) -> list[str]:
    x0, y0 = _tile_xy(west, north, z)
    x1, y1 = _tile_xy(east, south, z)
    return [_quadkey(x, y, z) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def trees_meta(area: Area, grid: Grid) -> tuple[np.ndarray, dict]:
    from shapely.geometry import box, shape

    west, south, east, north = transform_bounds(grid.crs, "EPSG:4326", *grid.bounds)
    keys = canopy_quadkeys(west, south, east, north)
    canopy = np.zeros(grid.shape, np.float32)
    dates = set()
    aoi = box(west, south, east, north)
    for q in keys:
        canopy = np.maximum(canopy, _warp_window(f"{CHM_BASE}/chm/{q}.tif", [1], grid, Resampling.bilinear)[0])
        try:
            meta = _get_json(f"{CHM_BASE}/metadata/{q}.geojson")
            for f in meta["features"]:
                if shape(f["geometry"]).intersects(aoi):
                    dates.add(f["properties"].get("acq_date"))
        except Exception:  # dates are nice to have, not essential
            pass
    return canopy, {
        "source": "Meta/WRI global canopy height v2 (dinov3_global_chm_v2_ml3)", "fallback": False,
        "tiles": keys, "imagery_dates": sorted(d for d in dates if d),
        "licence": "CC BY 4.0 as listed on registry.opendata.aws/dataforgood-fb-forests (v2 not separately "
                   "confirmed). Credit: Meta and World Resources Institute (WRI), High Resolution Canopy Height "
                   "Maps; source imagery (c) Maxar",
    }


# --------------------------------------------------------------------------- build / load
def _write(path, arr, grid: Grid):
    with rasterio.open(path, "w", driver="GTiff", height=grid.shape[0], width=grid.shape[1], count=1,
                       dtype="float32", crs=grid.crs, transform=grid.transform, compress="deflate") as dst:
        dst.write(arr.astype(np.float32), 1)


def build(area: Area, refresh: bool = False) -> dict:
    folder = area.data_dir
    meta_file = folder / "sources.json"
    if meta_file.exists() and not refresh:
        return json.loads(meta_file.read_text())
    grid = grid_for(area)
    sources = {}
    try:
        b, sources["buildings"] = buildings_google(area, grid)
    except Exception as e:  # noqa: BLE001
        print(f"!! Google Open Buildings failed: {e}\n!! Using the OpenStreetMap fallback (labelled in sources.json).")
        b, sources["buildings"] = buildings_osm(area, grid)
        sources["buildings"]["primary_error"] = str(e)
    try:
        t, sources["trees"] = trees_meta(area, grid)
    except Exception as e:  # noqa: BLE001
        print(f"!! Meta canopy height failed: {e}\n!! FALLBACK: no trees at all (shade from trees is missing).")
        t = np.zeros(grid.shape, np.float32)
        sources["trees"] = {"source": "FALLBACK: none (no tree data)", "fallback": True, "primary_error": str(e)}
    # A canopy model can mistake roofs for trees: drop canopy on building cells.
    t = np.where(b > 0, 0.0, t)
    _write(folder / "buildings_height.tif", b, grid)
    _write(folder / "canopy_height.tif", t, grid)
    sources["grid"] = {"crs": grid.crs, "cell_m": area.grid_m, "shape": list(grid.shape), "bounds": list(grid.bounds)}
    meta_file.write_text(json.dumps(sources, indent=2))
    _load.cache_clear()
    return sources


@dataclass
class Layers:
    building: np.ndarray
    canopy: np.ndarray
    bounds: tuple[float, float, float, float]
    transform: rasterio.Affine

    @property
    def canopy_mask(self) -> np.ndarray:
        return self.canopy >= TREE_MIN_M

    @property
    def surface(self) -> np.ndarray:
        """Tallest thing in each cell. Low canopy (< 3 m) is ignored."""
        return np.maximum(self.building, np.where(self.canopy_mask, self.canopy, 0.0))


@lru_cache(maxsize=4)
def _load(folder: str) -> Layers:
    with rasterio.open(f"{folder}/buildings_height.tif") as ds:
        b = ds.read(1)
        bounds, transform = tuple(ds.bounds), ds.transform
    with rasterio.open(f"{folder}/canopy_height.tif") as ds:
        t = ds.read(1)
    return Layers(b, t, bounds, transform)


def load(area: Area) -> Layers:
    build(area)
    return _load(str(area.data_dir))


def run(area: Area, refresh: bool = False) -> dict:
    import matplotlib.pyplot as plt
    import osmnx as ox

    from . import streets

    sources = build(area, refresh=refresh)
    L = load(area)
    edges = ox.graph_to_gdfs(streets.load_projected(area), nodes=False)
    minx, miny, maxx, maxy = L.bounds
    ext = (minx, maxx, miny, maxy)
    fig, axes = plt.subplots(1, 2, figsize=(13, 6.5))
    for ax, arr, title, cmap in ((axes[0], L.building, "Building height (m)", "magma"),
                                 (axes[1], L.canopy, "Tree canopy height (m)", "Greens")):
        im = ax.imshow(np.ma.masked_where(arr <= 0, arr), cmap=cmap, extent=ext, interpolation="nearest")
        edges.plot(ax=ax, color="#1f77b4", linewidth=0.5)
        cx, cy = area.center_xy
        ax.plot([cx - area.radius_m, cx + area.radius_m, cx + area.radius_m, cx - area.radius_m, cx - area.radius_m],
                [cy - area.radius_m, cy - area.radius_m, cy + area.radius_m, cy + area.radius_m, cy - area.radius_m],
                "k--", lw=0.8)
        ax.set_title(title)
        ax.set_xticks([])
        ax.set_yticks([])
        fig.colorbar(im, ax=ax, shrink=0.7)
    fig.suptitle("Heights with streets on top (dashed square = study area)")
    fig.tight_layout()
    png = area.out_dir / "heights.png"
    fig.savefig(png, dpi=130)
    plt.close(fig)
    return {"buildings": sources["buildings"]["source"], "trees": sources["trees"]["source"],
            "building_cells_pct": round(float((L.building > 0).mean()) * 100, 1),
            "tree_cells_pct": round(float(L.canopy_mask.mean()) * 100, 1),
            "max_building_m": round(float(L.building.max()), 1), "max_tree_m": round(float(L.canopy.max()), 1),
            "image": str(png)}
