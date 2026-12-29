"""Unit tests: sun position, shadow length and direction, street scoring, route cost."""

import math

import networkx as nx
import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.geometry import LineString

from noonless import config, routing, scores, shadows, sun


# ---------------------------------------------------------------- config
def test_utm_zone_from_location():
    assert config.utm_epsg(13.04, 80.23) == 32644      # Chennai
    assert config.utm_epsg(51.5, -0.12) == 32630       # London
    assert config.utm_epsg(-33.9, 151.2) == 32756      # Sydney (south)


# ---------------------------------------------------------------- sun
def test_equinox_noon_elevation_is_90_minus_latitude():
    lat, lon = 13.0, 80.25
    times = pd.date_range("2026-03-20 11:30", "2026-03-20 13:00", freq="1min", tz="Asia/Kolkata")
    df = sun.position(lat, lon, times)
    assert df["elevation"].max() == pytest.approx(90 - lat, abs=1.0)


def test_sun_rises_in_east_sets_in_west_and_night_is_negative():
    times = pd.DatetimeIndex(["2026-03-21 08:00", "2026-03-21 17:00", "2026-03-21 23:00"]).tz_localize("Asia/Kolkata")
    df = sun.position(13.04, 80.23, times)
    assert 70 < df["azimuth"].iloc[0] < 110      # morning: east
    assert 250 < df["azimuth"].iloc[1] < 290     # evening: west
    assert df["elevation"].iloc[2] < 0           # night


# ---------------------------------------------------------------- shadows
def test_shadow_length_formula():
    assert sun.shadow_length(10, 45) == pytest.approx(10.0)
    assert sun.shadow_length(10, 30) == pytest.approx(10 / math.tan(math.radians(30)))
    assert sun.shadow_length(10, -5) == math.inf


def test_shadow_direction_is_opposite_the_sun():
    assert sun.shadow_direction(90) == 270   # sun in the east -> shadow points west
    assert sun.shadow_direction(270) == 90
    assert sun.shadow_direction(180) == 0


def test_tower_casts_shadow_away_from_sun_with_right_length():
    # 10 m tower in the middle of a 101 x 101 m grid, sun in the east at 45 deg
    grid = np.zeros((101, 101), np.float32)
    grid[50, 50] = 10.0
    shaded = shadows.cast(grid, 1.0, 45.0, 90.0)
    row = shaded[50]
    west = np.where(row[:50])[0]
    assert not row[51:].any()                       # nothing shaded on the sunny (east) side
    assert 50 - west.min() == pytest.approx(10, abs=1)  # shadow ~10 m long, to the west
    assert shaded.sum() == pytest.approx(10, abs=2)


def test_sun_from_south_shades_north_side():
    grid = np.zeros((51, 51), np.float32)
    grid[25, 25] = 5.0
    shaded = shadows.cast(grid, 1.0, 45.0, 180.0)
    rows = np.where(shaded[:, 25])[0]
    assert rows.max() < 25 and rows.min() >= 19     # north = smaller row numbers


def test_night_is_all_shade_and_flat_ground_is_all_sun():
    flat = np.zeros((20, 20), np.float32)
    assert shadows.cast(flat, 1.0, -3.0, 90.0).all()
    assert not shadows.cast(flat, 1.0, 30.0, 90.0).any()


# ---------------------------------------------------------------- scoring
def test_sample_points_every_2m_including_ends():
    geoms = np.array([LineString([(0, 0), (10, 0)]), LineString([(0, 0), (0, 1)])])
    idx, x, y = scores.sample_points(geoms, 2.0)
    assert list(x[idx == 0]) == [0, 2, 4, 6, 8, 10]
    assert list(y[idx == 1]) == [0, 1]


def test_sun_share_is_fraction_of_sunny_points():
    idx = np.array([0, 0, 0, 0, 1, 1])
    sunny = np.array([True, False, True, True, False, False])
    assert list(scores.sun_share(idx, sunny, 2)) == [0.75, 0.0]


# ---------------------------------------------------------------- routing
def test_edge_cost():
    assert routing.edge_cost(100, 0.0, 5) == 100
    assert routing.edge_cost(100, 1.0, 2) == 300
    assert routing.edge_cost(100, 0.5, 0) == 100
    with pytest.raises(ValueError):
        routing.edge_cost(100, 0.5, -1)


class _Identity:
    def transform(self, x, y):
        return x, y


def _toy_router():
    """A -> B direct is 100 m in full sun; A -> C -> B is 140 m in full shade."""
    G = nx.MultiDiGraph()
    for n, (x, y) in {1: (0, 0), 2: (100, 0), 3: (50, 50)}.items():
        G.add_node(n, x=x, y=y)
    for u, v, L in [(1, 2, 100), (1, 3, 70), (3, 2, 70)]:
        G.add_edge(u, v, 0, length=L, geometry=LineString([(G.nodes[u]["x"], G.nodes[u]["y"]),
                                                            (G.nodes[v]["x"], G.nodes[v]["y"])]))
    r = object.__new__(routing.Router)
    r.G, r.speed, r._to_ll = G, 1.0, _Identity()
    shares = pd.Series({(1, 2, 0): 1.0, (1, 3, 0): 0.0, (3, 2, 0): 0.0})
    return r, shares


def test_shortest_vs_shade_first():
    r, shares = _toy_router()
    short = r.route(1, 2, shares, 0.0)
    assert short.nodes == [1, 2] and short.length_m == 100 and short.sun_m == 100
    # a = 0.3: sunny direct costs 130 < 140, still direct
    assert r.route(1, 2, shares, 0.3).nodes == [1, 2]
    # a = 1: sunny direct costs 200 > 140, take the shade
    shady = r.route(1, 2, shares, 1.0)
    assert shady.nodes == [1, 3, 2] and shady.sun_m == 0 and shady.shade_pct == 100


def test_night_shares_give_shortest_route():
    r, shares = _toy_router()
    night = shares * 0.0                       # sun down: no sun anywhere
    assert r.route(1, 2, night, 10.0).nodes == [1, 2]
