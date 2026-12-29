"""Stage 7: route finder.

Every street piece gets a cost:   cost = length * (1 + a * sun_share)
- a = 0: cost is plain length, so we get the shortest route.
- a = 2: a fully sunny metre "feels" like 3 metres, so shady detours win
  when they are not too long.
Dijkstra's algorithm then finds the path with the lowest total cost.
"""

from __future__ import annotations

from dataclasses import dataclass

import networkx as nx
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from . import streets
from .config import Area


def edge_cost(length: float, sun_share: float, a: float) -> float:
    if a < 0:
        raise ValueError("a must be >= 0")
    if not 0 <= sun_share <= 1:
        raise ValueError("sun_share must be between 0 and 1")
    return length * (1 + a * sun_share)


@dataclass
class Route:
    nodes: list
    edges: list            # (u, v, key)
    length_m: float
    sun_m: float
    shade_pct: float
    walk_min: float
    lonlat: list           # [[lat, lon], ...] for web maps

    def summary(self) -> dict:
        return {"length_m": round(self.length_m, 1), "sun_m": round(self.sun_m, 1),
                "shade_pct": round(self.shade_pct, 1), "walk_min": round(self.walk_min, 1)}


class Router:
    def __init__(self, area: Area):
        self.area = area
        self.G = streets.load_projected(area)
        self.node_ids = np.array(list(self.G.nodes))
        xy = np.array([(self.G.nodes[n]["x"], self.G.nodes[n]["y"]) for n in self.node_ids])
        self.tree = cKDTree(xy)
        self.speed = float(area.raw["routing"]["walk_speed_m_s"])
        self._to_xy = area.to_metric()
        self._to_ll = area.to_lonlat()

    def nearest(self, lat: float, lon: float) -> tuple[int, float]:
        """Closest street node to a point, and how far away it is (m)."""
        x, y = self._to_xy.transform(lon, lat)
        d, i = self.tree.query([x, y])
        return int(self.node_ids[i]), float(d)

    def set_costs(self, shares: pd.Series, a: float) -> None:
        lookup = shares.to_dict()
        for u, v, k, data in self.G.edges(keys=True, data=True):
            share = float(lookup.get((u, v, k), 1.0))  # unknown street -> treat as sunny
            data["sun_share"] = share
            data["cost"] = edge_cost(data["length"], share, a)

    def route(self, orig: int, dest: int, shares: pd.Series, a: float) -> Route:
        self.set_costs(shares, a)
        nodes = nx.dijkstra_path(self.G, orig, dest, weight="cost")
        return self._describe(nodes)

    def routes(self, pairs: list[tuple[int, int]], shares: pd.Series, a: float) -> list[Route]:
        """Many trips with the same shares and a: costs are set once."""
        self.set_costs(shares, a)
        return [self._describe(nx.dijkstra_path(self.G, o, d, weight="cost")) for o, d in pairs]

    def _describe(self, nodes: list) -> Route:
        edges, length, sun_m, coords = [], 0.0, 0.0, []
        for u, v in zip(nodes[:-1], nodes[1:]):
            k = min(self.G[u][v], key=lambda kk: self.G[u][v][kk]["cost"])
            d = self.G[u][v][k]
            edges.append((u, v, k))
            length += d["length"]
            sun_m += d["length"] * d["sun_share"]
            if "geometry" in d:
                xs, ys = d["geometry"].xy
                pts = list(zip(xs, ys))
                # make the line run from u to v
                ux, uy = self.G.nodes[u]["x"], self.G.nodes[u]["y"]
                if (pts[0][0] - ux) ** 2 + (pts[0][1] - uy) ** 2 > (pts[-1][0] - ux) ** 2 + (pts[-1][1] - uy) ** 2:
                    pts = pts[::-1]
            else:
                pts = [(self.G.nodes[u]["x"], self.G.nodes[u]["y"]), (self.G.nodes[v]["x"], self.G.nodes[v]["y"])]
            coords.extend(pts if not coords else pts[1:])
        if not coords:
            n = nodes[0]
            coords = [(self.G.nodes[n]["x"], self.G.nodes[n]["y"])]
        lonlat = [[round(lat, 6), round(lon, 6)] for lon, lat in
                  (self._to_ll.transform(x, y) for x, y in coords)]
        shade_pct = 100.0 * (1 - sun_m / length) if length > 0 else 100.0
        return Route(nodes, edges, length, sun_m, shade_pct, length / self.speed / 60.0, lonlat)


def compare(area: Area, start: tuple[float, float], end: tuple[float, float], date: str, time: str,
            a: float, router: Router | None = None, scorer=None) -> dict:
    """Shortest route and shade-first route between two (lat, lon) points."""
    from . import scores, sun

    router = router or Router(area)
    scorer = scorer or scores.Scorer(area)
    elev, azi = sun.at(area, date, time)
    shares = scorer.shares(date, time)
    o, do = router.nearest(*start)
    d, dd = router.nearest(*end)
    shortest = router.route(o, d, shares, 0.0)
    shady = router.route(o, d, shares, a)
    return {"sun": {"elevation": round(elev, 1), "azimuth": round(azi, 1), "night": elev <= 0},
            "snap_m": {"start": round(do, 1), "end": round(dd, 1)},
            "shortest": shortest, "shade_first": shady}
