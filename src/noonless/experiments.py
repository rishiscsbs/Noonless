"""Stage 9: experiments. How much extra walking buys how much less sun?

We pick random trips (fixed seed, so reruns give the same trips). For every
date, time and value of a we compare the shade-first route with the shortest:
- extra distance %  = (shade-first length - shortest length) / shortest length
- sun avoided %     = (sun metres saved) / (sun metres on the shortest routes)
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import routing, scores, sun
from .config import Area


def pick_trips(router: routing.Router, n: int, seed: int, min_m: float) -> list[tuple[int, int]]:
    rng = np.random.default_rng(seed)
    nodes = router.node_ids
    xy = router.tree.data
    trips, tries = [], 0
    while len(trips) < n and tries < n * 200:
        tries += 1
        i, j = rng.integers(0, len(nodes), 2)
        if i == j or math.dist(xy[i], xy[j]) < min_m:
            continue
        trips.append((int(nodes[i]), int(nodes[j])))
    return trips


def run(area: Area, quick: bool = False) -> dict:
    import matplotlib.pyplot as plt

    cfg = area.raw["experiments"]
    n = 20 if quick else int(cfg["trips"])
    dates = cfg["dates"][:1] if quick else cfg["dates"]
    times, a_values = cfg["times"], [float(a) for a in cfg["a_values"]]

    router = routing.Router(area)
    scorer = scores.Scorer(area)
    trips = pick_trips(router, n, int(cfg["seed"]), float(cfg["min_trip_m"]))
    if not trips:
        raise RuntimeError("No trips found: the area is too small for min_trip_m")

    rows = []
    for date in dates:
        for t in times:
            elev, _ = sun.at(area, date, t)
            shares = scorer.shares(date, t)
            base = router.routes(trips, shares, 0.0)
            for a in a_values:
                for k, (b, r) in enumerate(zip(base, router.routes(trips, shares, a))):
                    rows.append({"date": date, "time": t, "sun_elevation": round(elev, 1), "a": a, "trip": k,
                                 "short_m": b.length_m, "short_sun_m": b.sun_m,
                                 "shade_m": r.length_m, "shade_sun_m": r.sun_m})
    df = pd.DataFrame(rows)
    df.to_csv(area.out_dir / "experiments_trips.csv", index=False)

    g = df.groupby(["date", "time", "a"])
    summary = pd.DataFrame({
        "sun_elevation": g["sun_elevation"].first(),
        "extra_distance_pct": g.apply(lambda x: 100 * (x.shade_m.sum() - x.short_m.sum()) / x.short_m.sum(),
                                      include_groups=False),
        "sun_avoided_pct": g.apply(lambda x: 100 * (x.short_sun_m.sum() - x.shade_sun_m.sum())
                                   / max(x.short_sun_m.sum(), 1e-9), include_groups=False),
        "trips_changed_pct": g.apply(lambda x: 100 * (np.abs(x.shade_m - x.short_m) > 0.5).mean(),
                                     include_groups=False),
        "short_sun_share": g.apply(lambda x: x.short_sun_m.sum() / x.short_m.sum(), include_groups=False),
    }).round(2).reset_index()
    summary.to_csv(area.out_dir / "experiments_summary.csv", index=False)

    # --- trade-off curves: one panel per date, one line per time of day
    fig, axes = plt.subplots(1, len(dates), figsize=(4.6 * len(dates), 4.4), sharey=True, squeeze=False)
    colours = dict(zip(times, ["#e08214", "#b2182b", "#2166ac", "#1b7837", "#762a83"]))
    for ax, date in zip(axes[0], dates):
        for t in times:
            s = summary[(summary.date == date) & (summary.time == t)].sort_values("a")
            x = [0] + list(s.extra_distance_pct)
            y = [0] + list(s.sun_avoided_pct)
            ax.plot(x, y, "o-", color=colours[t], label=f"{t} (sun {s.sun_elevation.iloc[0]:.0f} deg)")
            for xi, yi, a in zip(x[1:], y[1:], s.a):
                ax.annotate(f"a={a:g}", (xi, yi), fontsize=7, xytext=(3, -8), textcoords="offset points")
        ax.set_title(pd.Timestamp(date).strftime("%d %b"))
        ax.set_xlabel("extra distance (%)")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    axes[0][0].set_ylabel("sun avoided (%)")
    fig.suptitle(f"How much extra walking buys how much less sun ({len(trips)} random trips, {area.name})")
    fig.tight_layout()
    png = area.out_dir / "experiments_tradeoff.png"
    fig.savefig(png, dpi=130)
    plt.close(fig)

    best = summary.loc[summary.a == (2.0 if 2.0 in a_values else a_values[0])]
    return {"trips": len(trips), "mean_trip_m": round(df[df.a == a_values[0]].groupby("trip").short_m.first().mean()
                                                       if len(df) else 0, 1),
            "at_a_2": best[["date", "time", "extra_distance_pct", "sun_avoided_pct", "trips_changed_pct"]]
            .to_dict("records"),
            "summary_csv": str(area.out_dir / "experiments_summary.csv"), "image": str(png)}
