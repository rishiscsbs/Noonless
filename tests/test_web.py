"""The landing page: addresses, honest figures, and photos that replace the drawings."""

import io
import json
import re

import pytest
from PIL import Image

from noonless import config, shapes3d, web


@pytest.fixture(scope="module")
def client():
    area = config.load()
    if not (area.data_dir / "buildings_height.tif").exists():
        pytest.skip("needs the downloaded test area: python -m noonless all")
    return web.create_app(area).test_client()


@pytest.fixture(autouse=True)
def photos(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "PHOTOS", tmp_path)
    return tmp_path


def facts(client):
    html = client.get("/").get_data(as_text=True)
    return json.loads(re.search(r"const FACTS = (.*);\n", html).group(1))


def test_landing_and_map_have_their_own_addresses(client):
    assert "Find my shade" in client.get("/").get_data(as_text=True)
    assert 'id="map"' in client.get("/map").get_data(as_text=True)


def test_landing_figures_come_from_the_model(client):
    f, area = facts(client), config.load()
    assert [s["time"] for s in f["slides"]] == ["08:00", "12:00", "16:00", "21:00"]
    assert [s["night"] for s in f["slides"]] == [False, False, False, True]
    assert f["width_m"] == 2 * area.radius_m and f["area"] == area.name
    noon = shapes3d.open_ground_shade_pct(area, f["date"], "12:00")
    assert f["slides"][1]["shade_pct"] == round(noon) and 0 < noon < 100


def test_photo_replaces_drawing_only_where_there_is_one(client, photos):
    assert all(s["photo"] is None for s in facts(client)["slides"])
    (photos / "noon.png").write_bytes(b"x")
    got = [s["photo"] for s in facts(client)["slides"]]
    assert got[1].startswith("/photo/noon?v=") and got[0] is got[2] is got[3] is None


def test_big_photo_is_sent_small_upright_and_without_hidden_data(client, photos):
    exif = Image.Exif()
    exif[0x0112] = 6            # the camera was held sideways
    exif[0x010E] = "secret"     # stands in for location and other hidden data
    Image.new("RGB", (3000, 2000), "orange").save(photos / "noon.jpg", exif=exif)
    r = client.get("/photo/noon?w=1280")
    img = Image.open(io.BytesIO(r.data))
    assert img.size == (1280, 1920) and not img.getexif() and b"secret" not in r.data


def test_unusable_photo_requests_are_refused(client, photos):
    (photos / "noon.jpg").write_bytes(b"not a picture")
    for url in ("/photo/noon?w=640", "/photo/morning?w=640", "/photo/noon?w=99999", "/photo/other?w=640"):
        assert client.get(url).status_code == 404


def test_moving_sun_agrees_with_each_slide(client):
    f = facts(client)
    assert len(f["sun"]) == 96  # every 15 minutes
    for s in f["slides"]:
        h, m = map(int, s["time"].split(":"))
        assert f["sun"][(h * 60 + m) // 15] == pytest.approx([s["elevation"], s["azimuth"]], abs=0.11)
