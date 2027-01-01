"""The ground a race covers: how much it climbs, where, and how that compares with training.

A course is a list of evenly spaced heights in meters from start to finish, and nothing
else. It comes from a course file the athlete adds to a race, which the browser reduces to
heights so no map position is ever sent here, or from `courses.json` for a race whose
organizer publishes its course. The athlete's own file wins.

Map heights are rough, so every figure is approximate and small wiggles are not climbs.
The limits below are this app's own, not an official scale.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from app.domain.scenery import plain

FEET = 3.28084
KM_PER_MILE = 1.609344

# A rise or fall smaller than this is noise in the map, not ground a runner feels.
NOISE_M = 2.0
# Meters climbed per km from which a course counts as rolling, and as hilly.
ROLLING = 4.0
HILLY = 8.0
# A climb worth naming: at least 6 m (20 ft) up, rising faster than ground called flat.
CLIMB_M = 6.0
CLIMB_GRADE = ROLLING / 1000
MAX_CLIMBS = 6
# Real hills have dips in them. A climb is over once the road has given back this much,
# and flat road gives a little back all the time.
DIP_M = 4.0
# What the athlete is used to: runs from the last eight weeks, if there are enough of them.
TRAINING_DAYS = 56
TRAINING_RUNS = 5
TRAINING_KM = 30.0
# Heights sent to the screen. More would not show at phone width.
DRAWN = 161

# How far a course may be from the race's distance and still be its course: maps and watches
# rarely agree with a tape measure. The course file reader in the frontend uses the same limits.
FIT_KM = 0.5
FIT_SHARE = 0.06

KNOWN: list[dict] = json.loads((Path(__file__).parent / "courses.json").read_text(encoding="utf-8"))


def _turns(heights: list[float], smallest: float) -> list[int]:
    """Where the ground turns from up to down or back, skipping anything under `smallest`."""
    turns, rising, low, high = [0], None, 0, 0
    for i, height in enumerate(heights):
        if height > heights[high]:
            high = i
        if height < heights[low]:
            low = i
        if rising is not False and heights[high] - height >= smallest:
            turns.append(high)
            rising, low = False, i
        elif rising is not True and height - heights[low] >= smallest:
            turns.append(low)
            rising, high = True, i
    turns += [high if rising else low, len(heights) - 1] if rising is not None else [len(heights) - 1]
    return sorted(set(turns))


def read(heights: list[float], distance_km: float) -> dict:
    """What a runner wants to know about a course, in meters and km."""
    step = distance_km / (len(heights) - 1)
    changes = [heights[b] - heights[a] for a, b in pairwise(_turns(heights, NOISE_M))]
    climb = sum(change for change in changes if change > 0)
    top = max(range(len(heights)), key=heights.__getitem__)
    # Tilt the whole course down by the gentlest grade worth naming. What still rises is a climb,
    # and it starts where the road really turns up instead of at the lowest point miles before.
    tilted = [height - i * step * 1000 * CLIMB_GRADE for i, height in enumerate(heights)]
    climbs = [
        {"fromKm": round(a * step, 2), "km": round((b - a) * step, 2), "climbM": round(heights[b] - heights[a], 1),
         "gradePct": round((heights[b] - heights[a]) / ((b - a) * step * 10), 1)}
        for a, b in pairwise(_turns(tilted, DIP_M)) if tilted[b] > tilted[a] and heights[b] - heights[a] >= CLIMB_M
    ]
    biggest = sorted(climbs, key=lambda row: -row["climbM"])[:MAX_CLIMBS]
    per_km = climb / distance_km
    return {
        "climbM": round(climb, 1), "descentM": round(climb - sum(changes), 1),
        "lowM": round(min(heights), 1), "highM": round(heights[top], 1), "highKm": round(top * step, 2),
        "kind": "hilly" if per_km >= HILLY else "rolling" if per_km >= ROLLING else "flat",
        "climbs": sorted(biggest, key=lambda row: row["fromKm"]),
    }


def known_course(race: dict) -> dict | None:
    """A course the app already has. Races carry no location, so the name and distance decide."""
    name = f" {plain(str(race.get('name') or ''))} "
    distance = race.get("distanceKm") or 0
    return next((course for course in KNOWN if f" {course['named']} " in name
                 and not any(f" {word} " in name for word in course.get("notNamed", []))
                 and abs(distance - course["distanceKm"]) < 1 and race.get("sport", "running") == "running"), None)


def _course(race: dict) -> tuple[list[float], dict] | None:
    distance = race.get("distanceKm") or 0
    if race.get("sport") == "triathlon":
        return None  # Each leg has its own.
    own = race.get("course") or {}
    if own.get("heightsM") and distance and abs(own.get("distanceKm", 0) - distance) <= max(FIT_KM, distance * FIT_SHARE):
        return own["heightsM"], {"own": True}
    known = known_course(race)
    return (known["heightsM"], {"own": False, **known["source"]}) if known else None


def _drawn(heights: list[float]) -> list[float]:
    if len(heights) <= DRAWN:
        return heights
    at = [i * (len(heights) - 1) / (DRAWN - 1) for i in range(DRAWN)]
    return [round(heights[int(x)] + (heights[min(int(x) + 1, len(heights) - 1)] - heights[int(x)]) * (x % 1), 1) for x in at]


def course_view(race: dict) -> dict | None:
    """A race or triathlon leg's course for the Races page, or None when there is none."""
    course = _course(race)
    if course is None:
        return None
    heights, source = course
    return {**read(heights, float(race["distanceKm"])), "heightsM": _drawn(heights), "source": source}


def without_heights(race: dict | None) -> dict | None:
    """The race without its raw heights, for responses that never draw them."""
    if race is None:
        return None
    slim = {key: value for key, value in race.items() if key != "course"}
    if race.get("legs"):
        slim["legs"] = [{key: value for key, value in leg.items() if key != "course"} for leg in race["legs"]]
    return slim


def training_climb(activities: list[dict], as_of: date) -> float | None:
    """Meters climbed per km on recent runs, as the watch recorded them. None with too little to go on."""
    since = (as_of - timedelta(days=TRAINING_DAYS)).isoformat()
    runs = [(row["distanceMeters"] / 1000, row["elevationGain"]) for row in activities
            if row.get("sport") == "running" and since <= (row.get("date") or "") <= as_of.isoformat()
            and type(row.get("distanceMeters")) in (int, float) and type(row.get("elevationGain")) in (int, float)
            and row["distanceMeters"] > 0 and row["elevationGain"] >= 0]
    distance = sum(km for km, _ in runs)
    if len(runs) < TRAINING_RUNS or distance < TRAINING_KM:
        return None
    return round(sum(climb for _, climb in runs) / distance, 1)


def add_courses(board: dict, activities: list[dict], as_of: date) -> dict:
    """The race board with each race's course on it, and what the athlete's own runs climb."""
    def with_course(race: dict) -> dict:
        slim = {**without_heights(race), "course": course_view(race)}
        if race.get("legs"):
            slim["legs"] = [{**leg, "course": course_view(leg) if leg.get("course") else None} for leg in race["legs"]]
        return slim
    return {**board, "races": [with_course(race) for race in board["races"]], "trainingClimbPerKm": training_climb(activities, as_of)}


def course_for_coach(race: dict) -> dict | None:
    """The course as numbers and fixed words, in feet and miles. No race name, street or place."""
    course = _course(race)
    if course is None:
        return None
    heights, source = course
    miles = float(race["distanceKm"]) / KM_PER_MILE
    ground = read(heights, float(race["distanceKm"]))
    return {
        "kind": ground["kind"],
        "climbFt": round(ground["climbM"] * FEET), "descentFt": round(ground["descentM"] * FEET),
        "climbFtPerMile": round(ground["climbM"] * FEET / miles, 1),
        "highPointMile": round(ground["highKm"] / KM_PER_MILE, 1),
        "climbs": [{"startMile": round(row["fromKm"] / KM_PER_MILE, 1), "lengthMiles": round(row["km"] / KM_PER_MILE, 1),
                    "climbFt": round(row["climbM"] * FEET), "gradePct": row["gradePct"]} for row in ground["climbs"]],
        **({"loops": source["loops"]} if source.get("loops") else {}),
    }
