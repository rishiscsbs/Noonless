"""Command line: python -m noonless <stage> [options]

Stages: streets, heights, sun, shadows, scores, route, web, experiments, all
"""

from __future__ import annotations

import argparse
import json
import time as _time

from . import config


def _print(title: str, result) -> None:
    print(f"\n== {title} ==")
    print(json.dumps(result, indent=2, default=str))


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="noonless", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stage", choices=["streets", "heights", "sun", "shadows", "scores", "route",
                                     "web", "experiments", "all"])
    p.add_argument("--config", help="path to a config file (default: config.yaml)")
    p.add_argument("--lat", type=float, help="override centre latitude")
    p.add_argument("--lon", type=float, help="override centre longitude")
    p.add_argument("--radius", type=float, help="override radius in metres (half the width)")
    p.add_argument("--date", default="2026-03-21", help="YYYY-MM-DD (default 2026-03-21)")
    p.add_argument("--times", nargs="+", default=["09:00", "12:00", "16:00"], help="HH:MM ...")
    p.add_argument("--time", default="12:00", help="HH:MM for route")
    p.add_argument("--a", type=float, help="sun avoidance for route (default from config)")
    p.add_argument("--start", help="route start 'lat,lon'")
    p.add_argument("--end", help="route end 'lat,lon'")
    p.add_argument("--port", type=int, default=5000, help="web server port")
    p.add_argument("--quick", action="store_true", help="experiments: fewer trips, one date")
    p.add_argument("--refresh", action="store_true", help="download again instead of using saved data")
    args = p.parse_args(argv)

    area = config.load(args.config, lat=args.lat, lon=args.lon, radius_m=args.radius)
    print(f"Area: {area.name} | centre {area.lat}, {area.lon} | {2 * area.radius_m:.0f} m square | "
          f"{area.crs} | {area.timezone}\nData: {area.data_dir}\nOutputs: {area.out_dir}")
    t0 = _time.time()
    s = args.stage

    if s in ("streets", "all"):
        from . import streets
        _print("Stage 2: streets", streets.run(area, refresh=args.refresh))
    if s in ("heights", "all"):
        from . import heights
        _print("Stage 3: heights", heights.run(area, refresh=args.refresh))
    if s in ("sun", "all"):
        from . import sun
        _print("Stage 4: sun", sun.run(area, args.date))
    if s in ("shadows", "all"):
        from . import shadows
        _print("Stage 5: shadows", shadows.run(area, args.date, args.times))
    if s in ("scores", "all"):
        from . import scores
        _print("Stage 6: scores", scores.run(area, args.date, args.times))
    if s == "route":
        from . import routing
        if not (args.start and args.end):
            p.error("route needs --start lat,lon and --end lat,lon")
        a = args.a if args.a is not None else float(area.raw["routing"]["default_a"])
        res = routing.compare(area, tuple(map(float, args.start.split(","))),
                              tuple(map(float, args.end.split(","))), args.date, args.time, a)
        out = {"sun": res["sun"], "snap_m": res["snap_m"], "a": a,
               "shortest": res["shortest"].summary(), "shade_first": res["shade_first"].summary()}
        _print("Stage 7: route", out)
    if s == "experiments":
        from . import experiments
        _print("Stage 9: experiments", experiments.run(area, quick=args.quick))
    print(f"\nDone in {_time.time() - t0:.1f} s")
    if s == "web":
        from . import web
        web.serve(area, port=args.port)


if __name__ == "__main__":
    main()
