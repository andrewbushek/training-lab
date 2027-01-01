"""Which area a run or race belongs to, and the photo shown with it.

Matching is by area only: centers are public landmarks, never a recorded start
point, and nothing here looks anything up over the network. The photos show
where the athlete trains, so they are served behind sign-in and named only in
private responses, never in the app's public files.
"""

from __future__ import annotations

import json
import math
import unicodedata
from collections import Counter
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from zlib import crc32

# Everything personal about places is data in this folder: the areas (places.json), and each
# area's photos with their credits (photos.json).
FOLDER = Path(__file__).resolve().parents[1] / "photos"
PLACES: dict[str, list[dict]] = json.loads((FOLDER / "places.json").read_text(encoding="utf-8"))
PHOTOS: dict[str, list[dict]] = json.loads((FOLDER / "photos.json").read_text(encoding="utf-8"))

# A run shows the neighborhood it spent the most time in.
NEIGHBORHOODS = tuple(PLACES["neighborhoods"])
# The city it started in stands in for everywhere else, and for races. Garmin names a run after
# its municipality, which "also" lists when that isn't the name people use.
CITIES = tuple(PLACES["cities"])
# Tracks are stored as meters from the start, made with this scale (garmin/map.py).
METERS_PER_DEGREE = 111_320


def start_point(activity: dict) -> tuple[float, float] | None:
    """Where the route's first point is, or without a recorded route, where Garmin says it started."""
    lat, lon = activity.get("routeStart") or (activity.get("startLat"), activity.get("startLon"))
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in (lat, lon)):
        return None
    return (lat, lon) if abs(lat) < 85 and abs(lon) <= 180 else None


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


def _nearest(places: tuple, lat: float, lon: float) -> dict | None:
    distance, place = min(((_km(lat, lon, row["lat"], row["lon"]), row) for row in places), key=lambda pair: pair[0], default=(0, None))
    return place if place and distance <= place["radiusKm"] else None


def _track(activity: dict, start: tuple[float, float]) -> list[tuple[float, float]]:
    per_lon = METERS_PER_DEGREE * math.cos(math.radians(start[0]))
    try:
        return [(start[0] + float(y) / METERS_PER_DEGREE, start[1] + float(x) / per_lon) for x, y, *_ in activity.get("polyline") or []] or [start]
    except (TypeError, ValueError):
        return [start]


def plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join("".join(char if char.isalnum() else " " for char in folded.lower()).split())


def _scene(place: dict, turn: int) -> dict:
    photos = PHOTOS.get(place["id"])
    return {"id": place["id"], "place": place["name"], "photo": photos[turn % len(photos)] if photos else None}


def _city_in(name: object) -> dict | None:
    words = f" {plain(str(name or ''))} "
    return next((city for city in CITIES if any(f" {plain(known)} " in words for known in (city["name"], city.get("also")) if known)), None)


def _turn(activity: dict, everything: Iterable[dict]) -> int:
    """An area's photos take turns, by day and then by start, so neighbors in a list differ and a run keeps its own."""
    day, start = str(activity.get("date") or "")[:10], str(activity.get("startedAtUtc") or "")
    try:
        first = date.fromisoformat(day).toordinal()
    except ValueError:
        return crc32(str(activity.get("id") or "").encode())
    return first + sum(str(other.get("date") or "")[:10] == day and str(other.get("startedAtUtc") or "") < start for other in everything)


def activity_scene(activity: dict, everything: Iterable[dict] = ()) -> dict | None:
    """`everything` is the whole log, to tell the day's sessions apart."""
    start, turn = start_point(activity), _turn(activity, everything)
    if start is None:
        # No location came with it, so only a city in its name counts.
        city = _city_in(activity.get("name"))
        return _scene(city, turn) if city else None
    track = _track(activity, start)
    seen = Counter(place["id"] for place in (_nearest(NEIGHBORHOODS, *point) for point in track) if place)
    if seen:
        best, points = seen.most_common(1)[0]
        # Passing through is not enough: at least a fifth of the run.
        if points * 5 >= len(track):
            return _scene(next(place for place in NEIGHBORHOODS if place["id"] == best), turn)
    city = _nearest(CITIES, *start)
    return _scene(city, turn) if city else None


def day_scene(scene: dict | None, day: date) -> dict | None:
    """The same area with a new photo each day, for a card whose run hasn't happened yet."""
    photos = PHOTOS.get(scene["id"]) if scene else None
    return {**scene, "photo": photos[day.toordinal() % len(photos)]} if photos else scene


def race_scene(race: dict) -> dict | None:
    """Races carry no location, so only a city named in the race counts."""
    city = _city_in(race.get("name"))
    return _scene(city, crc32(str(race.get("id") or "").encode())) if city else None


def race_board(athlete: dict, activities: list[dict]) -> dict:
    """Every saved race in date order. The browser splits upcoming from past by its own date."""
    races = sorted((race for race in athlete.get("races") or [] if race.get("date")), key=lambda race: race["date"])
    recent = sorted(activities, key=lambda row: row.get("date") or "", reverse=True)
    training = next((scene for row in recent if (scene := activity_scene(row, activities))), None)
    return {
        "races": [{**race, "scene": race_scene(race)} for race in races],
        "primaryRaceId": athlete.get("primaryRaceId"),
        # Stands in when a race's own area has no photo; the card says so.
        "trainingScene": training,
    }


def photo_file(photo_id: str, small: bool = False) -> Path | None:
    """Only photos listed in the credits exist, so no other file can be asked for."""
    if not any(photo["id"] == photo_id for photos in PHOTOS.values() for photo in photos):
        return None
    return FOLDER / f"{photo_id}{'-small' if small else ''}.webp"
