"""Stage 8: web map. A small local server (Flask) answers route requests;
the page (MapLibre, flat or 3D) lets you click start and end
and choose the date, time and sun avoidance a.

Shade for a new date/time is computed on first use and then cached on disk.
Times are rounded to the nearest 15 minutes so the cache stays small.
"""

from __future__ import annotations

import gzip
import re
import threading
from functools import lru_cache
from pathlib import Path

import pandas as pd
from flask import Flask, Response, jsonify, request, send_file

from . import heights, routing, scores, shapes3d, sun
from .config import Area

STATIC = Path(__file__).parent / "static"


def round_time(t: str, minutes: int = 15) -> str:
    ts = pd.Timestamp(f"2000-01-01 {t}").round(f"{minutes}min")
    return "23:45" if ts.day == 2 else ts.strftime("%H:%M")


def create_app(area: Area) -> Flask:
    app = Flask(__name__)
    router = routing.Router(area)
    scorer = scores.Scorer(area)
    shape_lock = threading.Lock()  # make the 3D blocks once, even if two pages ask together
    lock = threading.Lock()  # the router changes edge costs in place: one request at a time
    edges_ll = scorer.edges.to_crs("EPSG:4326")
    sources = heights.build(area)

    @lru_cache(maxsize=1)
    def shape_bytes():
        return gzip.compress(shapes3d.shapes(area), 5)  # 3 to 6 times smaller

    @lru_cache(maxsize=32)
    def shade_bytes(date, time):
        return shapes3d.shade_png(area, date, time)

    def args():
        date = request.args.get("date", "2026-03-21")
        time = request.args.get("time", "12:00")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not re.fullmatch(r"\d{2}:\d{2}", time):
            raise ValueError("date must be YYYY-MM-DD and time HH:MM")
        return date, round_time(time)

    @app.errorhandler(ValueError)
    def bad(e):
        return jsonify(error=str(e)), 400

    @app.get("/")
    def index():
        return send_file(STATIC / "index.html")

    @app.get("/api/info")
    def info():
        w, s, e, n = area.bounds_lonlat()
        return jsonify(name=area.name, center=[area.lat, area.lon], bounds=[[s, w], [n, e]],
                       corners=shapes3d.corners(area),
                       timezone=area.timezone, crs=area.crs, default_a=area.raw["routing"]["default_a"],
                       buildings=sources["buildings"]["source"], trees=sources["trees"]["source"])

    @app.get("/api/streets")
    def streets_layer():
        date, time = args()
        with lock:
            shares = scorer.shares(date, time)
        feats, seen = [], set()
        for (u, v, k), geom in zip(edges_ll.index, edges_ll.geometry):
            key = (min(u, v), max(u, v), k)
            if key in seen:
                continue
            seen.add(key)
            # an undirected street: average both directions (they share the same line)
            s = shares.get((u, v, k), 1.0)
            s2 = shares.get((v, u, k), s)
            feats.append({"type": "Feature", "properties": {"sun_share": round((s + s2) / 2, 3)},
                          "geometry": {"type": "LineString",
                                       "coordinates": [[round(x, 6), round(y, 6)] for x, y in geom.coords]}})
        elev, azi = sun.at(area, date, time)
        return jsonify(type="FeatureCollection", features=feats, time_used=time,
                       sun={"elevation": round(elev, 1), "azimuth": round(azi, 1), "night": elev <= 0})

    @app.get("/api/shapes")
    def shapes_layer():
        """Building and tree blocks for the 3D view."""
        with shape_lock:
            data = shape_bytes()
        return Response(data, mimetype="application/geo+json", headers={"Content-Encoding": "gzip"})

    @app.get("/api/shade.png")
    def shade_layer():
        """The router's shade map as a picture of the study square (see /api/info corners)."""
        date, time = args()
        with lock:
            png = shade_bytes(date, time)
        return Response(png, mimetype="image/png")

    @app.get("/api/sunpath")
    def sun_path():
        """Sun position every 15 minutes, for the small sun dial."""
        date, _ = args()
        t = sun.day_table(area, date, freq="15min")
        return jsonify(date=date, elevation=t["elevation"].tolist(), azimuth=t["azimuth"].tolist())

    @app.get("/api/route")
    def route():
        date, time = args()
        try:
            start = (float(request.args["slat"]), float(request.args["slon"]))
            end = (float(request.args["elat"]), float(request.args["elon"]))
            a = float(request.args.get("a", area.raw["routing"]["default_a"]))
        except (KeyError, ValueError):
            raise ValueError("need slat, slon, elat, elon and a number for a")
        if a < 0:
            raise ValueError("a must be 0 or more")
        with lock:
            res = routing.compare(area, start, end, date, time, a, router=router, scorer=scorer)
        far = max(res["snap_m"].values())
        out = {"sun": res["sun"], "snap_m": res["snap_m"], "time_used": time, "a": a}
        for name in ("shortest", "shade_first"):
            r = res[name]
            out[name] = {**r.summary(), "line": r.lonlat}
        if far > 150:
            out["warning"] = f"A point is {far:.0f} m from the nearest street in the study area."
        return jsonify(out)

    def warm_up():
        with shape_lock:
            shape_bytes()

    app.warm_up = warm_up
    return app


def serve(area: Area, port: int = 5000) -> None:
    app = create_app(area)
    threading.Thread(target=app.warm_up, daemon=True).start()  # 3D blocks ready before anyone asks
    print(f"\nOpen http://127.0.0.1:{port} in your browser. Press Ctrl+C to stop.")
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    from . import config

    serve(config.load())
