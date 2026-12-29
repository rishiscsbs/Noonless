"""Stage 5: shadow maps.

For every ground cell we walk along a straight line *toward the sun*.
At distance d the sun ray is d * tan(elevation) metres above the ground.
If any building or tree on that line is taller than the ray, the cell is in shadow.
Cells under tree canopy are always counted as shaded.
At night (sun below the horizon) there is no sun anywhere.
"""

from __future__ import annotations

import math

import numpy as np

from . import heights, sun
from .config import Area


def _shift(a: np.ndarray, dr: int, dc: int) -> np.ndarray:
    """out[r, c] = a[r + dr, c + dc]; cells that fall outside get 0."""
    out = np.zeros_like(a)
    h, w = a.shape
    r0, r1 = max(0, -dr), min(h, h - dr)
    c0, c1 = max(0, -dc), min(w, w - dc)
    if r0 < r1 and c0 < c1:
        out[r0:r1, c0:c1] = a[r0 + dr:r1 + dr, c0 + dc:c1 + dc]
    return out


def cast(surface: np.ndarray, res_m: float, elevation_deg: float, azimuth_deg: float,
         observer_h: float = 0.0) -> np.ndarray:
    """Boolean array, True where the ground is shaded by `surface` (heights in metres).

    The array is north-up: row 0 is the northern edge, column 0 the western edge.
    """
    if elevation_deg <= 0:
        return np.ones(surface.shape, dtype=bool)
    surface = np.nan_to_num(surface.astype(np.float32), nan=0.0)
    tan_e = math.tan(math.radians(elevation_deg))
    hmax = float(surface.max())
    shaded = np.zeros(surface.shape, dtype=bool)
    if hmax <= observer_h:
        return shaded
    max_d = (hmax - observer_h) / tan_e
    max_d = min(max_d, res_m * math.hypot(*surface.shape))
    east = math.sin(math.radians(azimuth_deg))
    north = math.cos(math.radians(azimuth_deg))
    last = None
    for step in range(1, int(max_d / res_m) + 1):
        d = step * res_m
        dr, dc = int(round(-north * step)), int(round(east * step))
        if (dr, dc) == last:
            continue
        last = (dr, dc)
        shaded |= _shift(surface, dr, dc) > observer_h + d * tan_e
    return shaded


def shade_map(area: Area, date: str, time: str) -> tuple[np.ndarray, float, float]:
    """Shade mask for the whole raster (cached). Returns (shaded, elevation, azimuth)."""
    elev, azi = sun.at(area, date, time)
    folder = area.data_dir / "shade"
    folder.mkdir(exist_ok=True)
    f = folder / f"{date.replace('-', '')}_{time.replace(':', '')}.npz"
    if f.exists():
        z = np.load(f)
        return np.unpackbits(z["bits"])[: int(np.prod(z["shape"]))].reshape(z["shape"]).astype(bool), elev, azi
    layers = heights.load(area)
    res = area.grid_m
    obs = float(area.raw["shade"]["observer_height_m"])
    shaded = cast(layers.surface, res, elev, azi, obs)
    shaded |= layers.canopy_mask
    np.savez_compressed(f, bits=np.packbits(shaded), shape=np.array(shaded.shape))
    return shaded, elev, azi


def run(area: Area, date: str, times: list[str]) -> dict:
    import matplotlib.pyplot as plt
    import osmnx as ox

    from . import streets

    layers = heights.load(area)
    Gp = streets.load_projected(area)
    edges = ox.graph_to_gdfs(Gp, nodes=False)
    minx, miny, maxx, maxy = layers.bounds
    fig, axes = plt.subplots(1, len(times), figsize=(6 * len(times), 6))
    axes = np.atleast_1d(axes)
    result = {}
    for ax, t in zip(axes, times):
        shaded, elev, azi = shade_map(area, date, t)
        ax.imshow(np.where(shaded, 0.25, 1.0), cmap="YlOrBr_r", vmin=0, vmax=1,
                  extent=(minx, maxx, miny, maxy), interpolation="nearest")
        ax.imshow(np.ma.masked_where(layers.building <= 0, layers.building), cmap="Greys", alpha=0.5,
                  extent=(minx, maxx, miny, maxy), interpolation="nearest")
        edges.plot(ax=ax, color="#1f77b4", linewidth=0.6)
        cx, cy = area.center_xy
        r = area.radius_m
        ax.set_xlim(cx - r, cx + r)
        ax.set_ylim(cy - r, cy + r)
        ground_shaded = float(shaded[layers.building <= 0].mean()) * 100
        ax.set_title(f"{date} {t}\nsun elev {elev:.1f} deg, azimuth {azi:.0f} deg\n"
                     f"{ground_shaded:.0f}% of open ground shaded")
        ax.set_xticks([])
        ax.set_yticks([])
        result[t] = {"elevation": round(elev, 1), "azimuth": round(azi, 1),
                     "ground_shaded_pct": round(ground_shaded, 1)}
    fig.suptitle("Dark orange = shade, cream = sun, faded = buildings, blue = streets")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    png = area.out_dir / f"shadows_{date}.png"
    fig.savefig(png, dpi=130)
    plt.close(fig)
    result["image"] = str(png)
    return result
