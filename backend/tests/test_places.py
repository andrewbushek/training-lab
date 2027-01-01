"""The areas and photos that come with this copy of the app, whichever they are: credited, clean,
and shown only to the signed-in athlete."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.domain import scenery
from app.domain.scenery import CITIES, NEIGHBORHOODS, PHOTOS, activity_scene, photo_file
from app.main import create_app
from app.store.memory import demo_store

AREAS = (*NEIGHBORHOODS, *CITIES)
pytestmark = pytest.mark.skipif(not AREAS, reason="no places added yet")


def test_every_area_is_a_circle_on_the_map():
    assert len({place["id"] for place in AREAS}) == len(AREAS)
    for place in AREAS:
        assert set(place) <= {"id", "name", "also", "lat", "lon", "radiusKm"} and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", place["id"])
        assert place["name"].strip() and abs(place["lat"]) < 85 and abs(place["lon"]) <= 180 and 0 < place["radiusKm"] <= 60
        assert activity_scene({"startLat": place["lat"], "startLon": place["lon"]})
    # Without GPS, a city is recognized by its name.
    assert all(activity_scene({"name": f"{name} Running"})["id"] == city["id"] for city in CITIES for name in (city["name"], city.get("also")) if name)


def test_every_area_has_credited_photos_in_both_sizes_and_no_file_is_left_over():
    assert set(PHOTOS) == {place["id"] for place in AREAS}
    photos = [photo for rows in PHOTOS.values() for photo in rows]
    assert all(PHOTOS.values()) and len({photo["id"] for photo in photos}) == len(photos)
    files = set()
    for photo in photos:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", photo["id"])
        credit = {"title", "author", "license", "licenseUrl", "source"}
        assert photo["subject"].strip() and photo["focus"]
        # Either someone else's work with a full credit, or the athlete's own and never named.
        assert credit.isdisjoint(photo) if photo.get("own") else all(photo[key].strip() for key in credit)
        assert photo.get("own") or (photo["source"].startswith("https://") and photo["licenseUrl"].startswith("https://"))
        for small, most in ((False, 260_000), (True, 30_000)):
            data = photo_file(photo["id"], small).read_bytes()
            assert data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) < most
            # Camera details can hold a place and a name.
            assert b"EXIF" not in data[:64] and b"XMP " not in data
            files.add(photo_file(photo["id"], small).name)
    assert files == {path.name for path in scenery.FOLDER.glob("*.webp")}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    return TestClient(create_app(demo_store(tmp_path / "overlay.json")))


def test_photos_are_served_privately_and_only_by_name(client, monkeypatch):
    photo = next(iter(PHOTOS.values()))[0]["id"]
    full, small = client.get(f"/api/photos/{photo}"), client.get(f"/api/photos/{photo}?small=true")
    assert full.status_code == small.status_code == 200 and len(small.content) < len(full.content)
    assert full.headers["content-type"] == "image/webp" and full.headers["cache-control"] == "no-store, private"
    for name in ("photos.json", "photos", "missing", f"{photo}.webp", "..%2F..%2Fmain.py"):
        assert client.get(f"/api/photos/{name}").status_code == 404
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    assert client.get(f"/api/photos/{photo}").status_code == 401


def test_the_public_app_never_names_the_areas():
    """Hosting serves the frontend to anyone, so places and photos stay in the private API."""
    frontend = scenery.FOLDER.parents[2] / "frontend"
    words = {place["name"].lower() for place in AREAS} | {photo["id"] for rows in PHOTOS.values() for photo in rows}
    for folder in ("app", "components", "lib", "data", "public"):
        for path in (frontend / folder).rglob("*"):
            if path.suffix in {".ts", ".tsx", ".css", ".json", ".html", ".js", ".webmanifest"}:
                text = path.read_text(encoding="utf-8").lower()
                assert not [word for word in words if word in text], path


def test_run_list_places_routes_without_naming_an_area(client):
    from app.services.views import _summary

    start = (AREAS[0]["lat"], AREAS[0]["lon"])
    row = _summary({"id": "synthetic", "date": "2026-12-01", "sport": "running", "startLat": start[0] + 1e-9, "startLon": start[1], "polyline": [[0, 0], [100, 100]]}, None)
    assert (row["startLat"], row["startLon"]) == start and row["route"] == [[0, 0], [100, 100]]
    assert "scene" not in row
    # Today's few latest sessions do name theirs, in the private response only.
    assert all("scene" in recent for recent in client.get("/api/today").json()["recent"])
    assert _summary({"id": "x", "date": "2026-12-01", "startLat": float("nan"), "startLon": 0.0}, None)["startLat"] is None
    json.dumps(client.get("/api/activities").json(), allow_nan=False)
