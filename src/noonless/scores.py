"""Stage 6: street sun scores.

Each street piece (edge) is sampled every 2 m. Each sample point is looked up
in the shade map. sun_share = sunny points / all points, from 0 (all shade)
to 1 (all sun).
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import osmnx as ox
import pandas as pd
import shapely

from . import heights, shadows, streets
from .config import Area


def edge_frame(area: Area) -> gpd.GeoDataFrame:
    """Projected edges with u, v, key, length and geometry."""
    Gp = streets.load_projected(area)
    return ox.graph_to_gdfs(Gp, nodes=False)[["length", "geometry"]]


def sample_points(geoms: np.ndarray, spacing: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points every `spacing` metres along each line, both ends included.

    Returns (edge_index, x, y).
    """
    lengths = shapely.length(geoms)
    counts = np.maximum(np.ceil(lengths / spacing).astype(int), 1) + 1
    idx = np.repeat(np.arange(len(geoms)), counts)
    # position of each point along its own line: 0, s, 2s, ..., and the end
    start = np.repeat(np.cumsum(counts) - counts, counts)
    k = np.arange(idx.size) - start
    dist = np.minimum(k * spacing, lengths[idx])
    dist[k == counts[idx] - 1] = lengths[idx][k == counts[idx] - 1]
    pts = shapely.line_interpolate_point(geoms[idx], dist)
    return idx, shapely.get_x(pts), shapely.get_y(pts)


def sun_share(edge_index: np.ndarray, sunny: np.ndarray, n_edges: int) -> np.ndarray:
    """Fraction of sunny sample points per edge."""
    total = np.bincount(edge_index, minlength=n_edges)
    sun = np.bincount(edge_index, weights=sunny.astype(float), minlength=n_edges)
    return np.divide(sun, total, out=np.ones(n_edges), where=total > 0)


class Scorer:
    """Keeps the sample points of every street so new times are fast to score."""

    def __init__(self, area: Area):
        self.area = area
        self.edges = edge_frame(area)
        layers = heights.load(area)
        self.bounds = layers.bounds
        self.shape = layers.surface.shape
        spacing = float(area.raw["shade"]["sample_spacing_m"])
        idx, x, y = sample_points(self.edges.geometry.values, spacing)
        res = area.grid_m
        minx, miny, maxx, maxy = self.bounds
        col = np.floor((x - minx) / res).astype(int)
        row = np.floor((maxy - y) / res).astype(int)
        inside = (row >= 0) & (row < self.shape[0]) & (col >= 0) & (col < self.shape[1])
        self.outside_points = int((~inside).sum())
        self.idx, self.row, self.col = idx[inside], row[inside], col[inside]
        self.n_points = int(inside.sum())

    def shares(self, date: str, time: str) -> pd.Series:
        """sun_share for every edge, indexed by (u, v, key). Cached as CSV."""
        folder = self.area.data_dir / "scores"
        folder.mkdir(exist_ok=True)
        f = folder / f"{date.replace('-', '')}_{time.replace(':', '')}.csv"
        if f.exists():
            s = pd.read_csv(f, index_col=[0, 1, 2])["sun_share"]
            if len(s) == len(self.edges):
                return s
        shaded, _, _ = shadows.shade_map(self.area, date, time)
        sunny = ~shaded[self.row, self.col]
        s = pd.Series(sun_share(self.idx, sunny, len(self.edges)), index=self.edges.index, name="sun_share")
        s.to_csv(f)
        return s


def run(area: Area, date: str, times: list[str]) -> dict:
    import matplotlib.pyplot as plt

    sc = Scorer(area)
    fig, axes = plt.subplots(1, len(times), figsize=(6 * len(times), 6.4))
    axes = np.atleast_1d(axes)
    result = {"edges": len(sc.edges), "sample_points": sc.n_points, "points_outside_raster": sc.outside_points}
    for ax, t in zip(axes, times):
        s = sc.shares(date, t)
        gdf = sc.edges.assign(sun_share=s.values)
        gdf.plot(ax=ax, column="sun_share", cmap="RdYlBu_r", vmin=0, vmax=1, linewidth=1.6, legend=True,
                 legend_kwds={"label": "sun share (0 = shade, 1 = sun)", "shrink": 0.7})
        w = gdf["length"].values
        mean = float(np.average(gdf["sun_share"], weights=w))
        ax.set_title(f"{date} {t}: length-weighted sun share {mean:.2f}")
        ax.set_axis_off()
        result[t] = {"mean_sun_share": round(mean, 3), "fully_shaded_edges": int((s == 0).sum()),
                     "fully_sunny_edges": int((s == 1).sum())}
    fig.tight_layout()
    png = area.out_dir / f"scores_{date}.png"
    fig.savefig(png, dpi=130)
    plt.close(fig)
    result["image"] = str(png)
    return result
