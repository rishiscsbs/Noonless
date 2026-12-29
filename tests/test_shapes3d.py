"""The 3D view must show the same data as the model: heights, places and shade."""

import io
import json

import numpy as np
import pytest
import shapely
from PIL import Image
from rasterio.transform import from_origin

from noonless import config, heights, shapes3d


@pytest.fixture
def area(tmp_path, monkeypatch):
    """A made-up 40 m square with one 12 m building in the north-east quarter and one tree."""
    a = config.load(radius_m=20)
    a.raw["paths"]["data"] = str(tmp_path)
    grid = heights.grid_for(a)
    b, t = np.zeros(grid.shape, np.float32), np.zeros(grid.shape, np.float32)
    m = int(a.margin_m)
    b[m + 5:m + 15, m + 25:m + 35] = 12
    t[m + 30:m + 36, m + 5:m + 11] = 8
    layers = heights.Layers(b, t, grid.bounds, grid.transform)
    monkeypatch.setattr(heights, "load", lambda _: layers)
    return a


def test_block_outline_and_height_follow_the_grid():
    h = np.zeros((40, 40))
    h[10:20, 5:25] = 9.0
    geoms, tall = shapes3d.blocks(h, from_origin(1000, 2000, 1, 1))
    assert len(geoms) == 1 and tall[0] == pytest.approx(9.0, abs=0.1)
    assert geoms[0].symmetric_difference(shapely.box(1005, 1980, 1025, 1990)).area < 5


def test_empty_grid_gives_no_blocks():
    geoms, tall = shapes3d.blocks(np.zeros((10, 10)), from_origin(0, 10, 1, 1))
    assert len(geoms) == 0 and len(tall) == 0


def test_shapes_are_in_the_right_place(area):
    feats = json.loads(shapes3d.shapes(area))["features"]
    kinds = {f["properties"]["kind"]: f for f in feats}
    assert kinds["building"]["properties"]["h"] == 12 and kinds["tree"]["properties"]["h"] == 8
    c = shapely.geometry.shape(kinds["building"]["geometry"]).centroid
    x, y = area.to_metric().transform(c.x, c.y)
    minx, _, _, maxy = area.bounds_xy()
    assert (x - minx, maxy - y) == (pytest.approx(30, abs=.5), pytest.approx(10, abs=.5))


def test_shade_picture_lies_opposite_the_sun_and_skips_roofs(area):
    # 16:00: the sun is in the west, so the building's shadow falls to its east
    img = np.array(Image.open(io.BytesIO(shapes3d.shade_png(area, "2026-03-21", "16:00"))).convert("RGBA"))[..., 3]
    minx, miny, maxx, maxy = area.bounds_xy()
    assert img.shape == (maxy - miny, maxx - minx)
    assert (img[8:12, 36:39] > 0).all()      # east of it
    assert (img[8:12, 15:23] == 0).all()     # west of it
    assert (img[6:14, 26:34] == 0).all()     # its own roof
    assert (img[31:35, 6:10] > 0).all()      # under the tree


def test_no_shade_picture_at_night(area):
    img = np.array(Image.open(io.BytesIO(shapes3d.shade_png(area, "2026-03-21", "23:00"))).convert("RGBA"))[..., 3]
    assert (img == 0).all()
