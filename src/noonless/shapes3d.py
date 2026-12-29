"""3D shapes and a shade picture for the web map.

Nothing here changes the model. It only turns existing results into things a browser can draw:

- shapes():    height grids -> blocks. Neighbouring cells of similar height become one outline
               with one height. Heights stay estimates (about 4 m real detail).
- shade_png(): the same shade map the router samples, as a see-through picture.
"""

from __future__ import annotations

import io
import json

import numpy as np
import shapely
from PIL import Image
from rasterio.features import shapes as outlines
from scipy import ndimage

from . import heights, shadows
from .config import Area

STEP_M = 3.0          # cells whose heights fall in the same 3 m step join into one block
MIN_BLOCK_M2 = 12     # smaller specks are noise at this data's detail
SHADE_RGB = (23, 57, 45)


def blocks(height: np.ndarray, transform, step: float = STEP_M, min_area: float = MIN_BLOCK_M2):
    """(outlines in map metres, mean height of each) for every group of similar cells."""
    smooth = ndimage.median_filter(np.nan_to_num(height), size=3)
    level = np.ceil(smooth / step).astype(np.int32)
    ids = np.zeros(level.shape, dtype=np.int32)
    n = 0
    for lv in np.unique(level[level > 0]):
        lab, k = ndimage.label(level == lv)
        ids[lab > 0] = lab[lab > 0] + n
        n += k
    if n == 0:
        return np.array([], dtype=object), np.array([])
    mean = np.concatenate([[0.0], ndimage.mean(smooth, ids, np.arange(1, n + 1))])
    geoms, tall = [], []
    for g, i in outlines(ids, mask=ids > 0, transform=transform):
        p = shapely.geometry.shape(g)
        if p.area >= min_area:
            geoms.append(p.simplify(0.75))
            tall.append(mean[int(i)])
    return np.array(geoms, dtype=object), np.array(tall)


def shapes(area: Area) -> bytes:
    """GeoJSON (as bytes) with building and tree blocks inside the study area."""
    layers = heights.load(area)
    to_ll = area.to_lonlat()
    square = shapely.box(*area.bounds_xy())
    feats = []
    for kind, grid in (("building", layers.building), ("tree", np.where(layers.canopy_mask, layers.canopy, 0.0))):
        geoms, tall = blocks(grid, layers.transform)
        for g, h in zip(shapely.intersection(geoms, square), tall):
            for p in getattr(g, "geoms", [g]):
                if p.geom_type != "Polygon" or p.area < 1:
                    continue
                rings = []
                for ring in (p.exterior, *p.interiors):
                    x, y = np.asarray(ring.coords).T
                    lon, lat = to_ll.transform(x, y)
                    rings.append(np.column_stack([lon, lat]).round(6).tolist())
                feats.append({"type": "Feature", "properties": {"kind": kind, "h": round(float(h), 1)},
                              "geometry": {"type": "Polygon", "coordinates": rings}})
    return json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")).encode()


def _window(area: Area, layers) -> tuple[slice, slice]:
    """Rows and columns of the height grid that cover the study area."""
    minx, miny, maxx, maxy = area.bounds_xy()
    gx, _, _, gy = layers.bounds
    r = area.grid_m
    return (slice(round((gy - maxy) / r), round((gy - miny) / r)),
            slice(round((minx - gx) / r), round((maxx - gx) / r)))


def corners(area: Area) -> list[list[float]]:
    """[lon, lat] of the study square: top left, top right, bottom right, bottom left.

    The square is straight in metres but very slightly turned in degrees, so all four are needed.
    """
    minx, miny, maxx, maxy = area.bounds_xy()
    t = area.to_lonlat()
    return [list(t.transform(x, y)) for x, y in ((minx, maxy), (maxx, maxy), (maxx, miny), (minx, miny))]


def open_ground_shade_pct(area: Area, date: str, time: str) -> float:
    """How much of the study square's ground, roofs left out, is shaded (0 to 100)."""
    shaded, _, _ = shadows.shade_map(area, date, time)
    layers = heights.load(area)
    w = _window(area, layers)
    ground = layers.building[w] <= 0
    return 100.0 * float(shaded[w][ground].mean()) if ground.any() else 0.0


def shade_png(area: Area, date: str, time: str) -> bytes:
    """Shaded open ground as a PNG, north up. Roofs are left clear: the model is about the ground.

    At night there is no sun to be shaded from, so the picture is empty.
    """
    shaded, elev, _ = shadows.shade_map(area, date, time)
    layers = heights.load(area)
    show = (shaded & (layers.building <= 0))[_window(area, layers)]
    if elev <= 0:
        show = np.zeros_like(show)
    # both palette entries share one colour, so no fringe appears when the browser smooths the edges
    img = Image.fromarray(show.astype(np.uint8), mode="P")
    img.putpalette([*SHADE_RGB, *SHADE_RGB])
    buf = io.BytesIO()
    img.save(buf, "PNG", transparency=bytes([0, 255]))
    return buf.getvalue()
