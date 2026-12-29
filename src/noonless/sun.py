"""Stage 4: where is the sun?

Two angles describe the sun's position:
- elevation: how high above the horizon (0 deg = on the horizon, 90 deg = straight up).
  Below 0 means night.
- azimuth: compass direction of the sun, measured clockwise from north
  (90 = east, 180 = south, 270 = west).
"""

from __future__ import annotations

import math

import pandas as pd
import pvlib

from .config import Area


def local_time(area: Area, date: str, time: str) -> pd.Timestamp:
    """'2026-03-21', '09:00' -> a time-zone-aware timestamp in the area's time zone."""
    return pd.Timestamp(f"{date} {time}").tz_localize(area.timezone)


def position(lat: float, lon: float, when) -> pd.DataFrame:
    """Sun elevation and azimuth (degrees) for one or more time-zone-aware times."""
    times = pd.DatetimeIndex([when] if isinstance(when, pd.Timestamp) else when)
    sp = pvlib.solarposition.get_solarposition(times, lat, lon)
    return pd.DataFrame({"elevation": sp["apparent_elevation"], "azimuth": sp["azimuth"]}, index=times)


def at(area: Area, date: str, time: str) -> tuple[float, float]:
    """(elevation, azimuth) at the centre of the area."""
    row = position(area.lat, area.lon, local_time(area, date, time)).iloc[0]
    return float(row["elevation"]), float(row["azimuth"])


def shadow_length(height_m: float, elevation_deg: float) -> float:
    """Length of the shadow of an object on flat ground. Infinite when the sun is down."""
    if elevation_deg <= 0:
        return math.inf
    return height_m / math.tan(math.radians(elevation_deg))


def shadow_direction(azimuth_deg: float) -> float:
    """Compass direction the shadow points to: opposite the sun."""
    return (azimuth_deg + 180.0) % 360.0


def day_table(area: Area, date: str, freq: str = "30min") -> pd.DataFrame:
    start = pd.Timestamp(f"{date} 00:00").tz_localize(area.timezone)
    times = pd.date_range(start, periods=int(pd.Timedelta("1D") / pd.Timedelta(freq)), freq=freq)
    df = position(area.lat, area.lon, times)
    df["sun_up"] = df["elevation"] > 0
    df["shadow_of_10m"] = [round(shadow_length(10, e), 1) if e > 0 else None for e in df["elevation"]]
    df["shadow_dir"] = [round(shadow_direction(a), 1) for a in df["azimuth"]]
    df.index = df.index.strftime("%H:%M")
    df.index.name = "time"
    return df.round(2)


def run(area: Area, date: str) -> dict:
    import matplotlib.pyplot as plt

    df = day_table(area, date)
    csv = area.out_dir / f"sun_{date}.csv"
    df.to_csv(csv)

    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(range(len(df)), df["elevation"], label="elevation (deg)")
    ax.plot(range(len(df)), df["azimuth"], label="azimuth (deg)")
    ax.axhline(0, color="grey", lw=0.8)
    ticks = list(range(0, len(df), 4))
    ax.set_xticks(ticks, [df.index[i] for i in ticks], rotation=45)
    ax.set_title(f"Sun position, {area.name}, {date} ({area.timezone})")
    ax.legend()
    fig.tight_layout()
    png = area.out_dir / f"sun_{date}.png"
    fig.savefig(png, dpi=130)
    plt.close(fig)

    up = df[df["sun_up"]]
    return {"sunrise_approx": up.index[0], "sunset_approx": up.index[-1],
            "max_elevation": float(df["elevation"].max()), "csv": str(csv), "image": str(png)}
