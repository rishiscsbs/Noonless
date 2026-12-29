"""Stage 2: download the walking street network from OpenStreetMap.

A street network is a graph:
- each crossing or dead end is a *node* (a dot),
- each piece of street between two nodes is an *edge* (a line),
- each edge carries its length, so a computer can add up lengths and
  find the cheapest path from one node to another.
"""

from __future__ import annotations

import networkx as nx
import osmnx as ox

from .config import Area

GRAPH_FILE = "streets.graphml"


def _setup_osmnx(area: Area) -> None:
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(area.cache_dir / "osmnx")
    ox.settings.log_console = False


def download(area: Area, refresh: bool = False) -> nx.MultiDiGraph:
    """Download (or load the saved copy of) the walk network, in lon/lat."""
    path = area.data_dir / GRAPH_FILE
    if path.exists() and not refresh:
        return ox.load_graphml(path)
    _setup_osmnx(area)
    west, south, east, north = area.bounds_lonlat()
    G = ox.graph_from_bbox(
        bbox=(west, south, east, north),
        network_type="walk",
        simplify=True,
        retain_all=False,  # keep only the largest connected piece
        truncate_by_edge=False,  # only streets whose both ends are inside the square
    )
    ox.save_graphml(G, path)
    return G


def load_projected(area: Area) -> nx.MultiDiGraph:
    """The saved network in the metric coordinate system (metres)."""
    G = download(area)
    return ox.project_graph(G, to_crs=area.crs)


def plot(area: Area, G: nx.MultiDiGraph) -> str:
    Gp = ox.project_graph(G, to_crs=area.crs)
    out = area.out_dir / "streets.png"
    fig, ax = ox.plot_graph(
        Gp, node_size=6, node_color="#d1495b", edge_color="#333333", edge_linewidth=0.8,
        bgcolor="white", show=False, close=False, figsize=(8, 8),
    )
    ax.set_title(f"Walking streets: {area.name}\n{len(G.nodes)} nodes, {len(G.edges)} edges", fontsize=10)
    fig.savefig(out, dpi=150, bbox_inches="tight")
    import matplotlib.pyplot as plt

    plt.close(fig)
    return str(out)


def run(area: Area, refresh: bool = False) -> dict:
    G = download(area, refresh=refresh)
    img = plot(area, G)
    total_km = sum(d["length"] for _, _, d in G.edges(data=True)) / 1000 / 2  # both directions stored
    return {"nodes": len(G.nodes), "edges": len(G.edges), "street_km_approx": round(total_km, 2),
            "graph": str(area.data_dir / GRAPH_FILE), "image": img}
