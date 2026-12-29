"""Load config.yaml and work out the study area, coordinate system and folders."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[2]


def utm_epsg(lat: float, lon: float) -> int:
    """EPSG code of the UTM zone that contains a point (326xx north, 327xx south)."""
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    zone = min(max(zone, 1), 60)
    return (32600 if lat >= 0 else 32700) + zone


def find_timezone(lat: float, lon: float) -> str:
    from timezonefinder import TimezoneFinder

    tz = TimezoneFinder().timezone_at(lat=lat, lng=lon)
    if tz is None:
        raise ValueError(f"No time zone found for {lat}, {lon}; set 'timezone' in config.yaml")
    return tz


@dataclass
class Area:
    name: str
    lat: float
    lon: float
    radius_m: float
    epsg: int
    timezone: str
    raw: dict = field(repr=False)

    # --- folders -----------------------------------------------------------
    @property
    def slug(self) -> str:
        return f"{self.lat:.5f}_{self.lon:.5f}_r{int(round(self.radius_m))}"

    @property
    def data_dir(self) -> Path:
        d = ROOT / self.raw["paths"]["data"] / self.slug
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def cache_dir(self) -> Path:
        """Shared downloads (tiles, manifests) reused by every area."""
        d = ROOT / self.raw["paths"]["data"] / "_cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def out_dir(self) -> Path:
        d = ROOT / self.raw["paths"]["outputs"] / self.slug
        d.mkdir(parents=True, exist_ok=True)
        return d

    # --- geometry ----------------------------------------------------------
    @property
    def crs(self) -> str:
        return f"EPSG:{self.epsg}"

    def to_metric(self) -> Transformer:
        return Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    def to_lonlat(self) -> Transformer:
        return Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)

    @property
    def center_xy(self) -> tuple[float, float]:
        return self.to_metric().transform(self.lon, self.lat)

    def bounds_xy(self, margin_m: float = 0.0) -> tuple[float, float, float, float]:
        """(minx, miny, maxx, maxy) in metres, snapped to whole metres."""
        cx, cy = self.center_xy
        r = self.radius_m + margin_m
        return (math.floor(cx - r), math.floor(cy - r), math.ceil(cx + r), math.ceil(cy + r))

    def bounds_lonlat(self, margin_m: float = 0.0) -> tuple[float, float, float, float]:
        """(west, south, east, north) in degrees covering the metric square."""
        minx, miny, maxx, maxy = self.bounds_xy(margin_m)
        t = self.to_lonlat()
        xs, ys = [], []
        for x in (minx, maxx):
            for y in (miny, maxy):
                lon, lat = t.transform(x, y)
                xs.append(lon)
                ys.append(lat)
        return (min(xs), min(ys), max(xs), max(ys))

    # --- settings shortcuts ------------------------------------------------
    @property
    def grid_m(self) -> float:
        return float(self.raw["heights"]["grid_m"])

    @property
    def margin_m(self) -> float:
        return float(self.raw["heights"]["margin_m"])


def load(path: str | Path | None = None, *, lat=None, lon=None, radius_m=None) -> Area:
    """Read config.yaml. lat/lon/radius_m, if given, override the file (handy for tests)."""
    path = Path(path) if path else ROOT / "config.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    a = raw["area"]
    lat = float(lat if lat is not None else a["center_lat"])
    lon = float(lon if lon is not None else a["center_lon"])
    radius = float(radius_m if radius_m is not None else a["radius_m"])

    crs = str(raw.get("crs", "auto"))
    epsg = utm_epsg(lat, lon) if crs == "auto" else int(crs.upper().replace("EPSG:", ""))

    tz = str(raw.get("timezone", "auto"))
    if tz == "auto":
        tz = find_timezone(lat, lon)

    name = a.get("name", "")
    if lat != float(a["center_lat"]) or lon != float(a["center_lon"]):
        name = f"Custom area ({lat:.4f}, {lon:.4f})"
    return Area(name=name, lat=lat, lon=lon, radius_m=radius, epsg=epsg, timezone=tz, raw=raw)
