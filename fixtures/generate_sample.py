"""Build an explicitly synthetic, generic demo block with invented training records.

No live user's profile or history is used. Demo profile values are never live defaults.
Run: cd backend && PYTHONPATH=. python ../fixtures/generate_sample.py
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


from app.domain.weather import adjust_pace, conditions_label  # noqa: E402

AS_OF = date(2026, 11, 6)
OUT = Path(__file__).resolve().parent / "sample.json"
# Optional: paths along real streets, as [latitude, longitude] points, for runs and rides to
# follow out and back. Without this file the sample has made-up shapes and no place.
ROUTES = Path(__file__).resolve().parent / "routes.json"
PATHS: list[dict] = json.loads(ROUTES.read_text(encoding="utf-8"))["paths"] if ROUTES.exists() else []
METERS_PER_DEGREE = 111_320


def dynamics(pace: float) -> dict:
    span = max(0.0, min(1.3, (pace - 250) / 90))
    return {
        "cadence": round(180 - 10 * span),
        "groundContactMs": round(224 + 34 * span),
        "strideLengthM": round(1.38 - 0.24 * span, 2),
        "verticalOscCm": round(6.7 + 1.5 * span, 1),
        "verticalRatio": round(6.1 + 0.8 * span, 1),
    }


def course(distance_m: float, seed: int, kind: str) -> list[list[float]]:
    rng = random.Random(seed)
    if kind == "loop":
        n = max(48, int(distance_m / 90))
        radius = distance_m / (2 * math.pi)
        points = []
        for i in range(n):
            angle = 2 * math.pi * i / n
            wobble = 1 + 0.07 * math.sin(3 * angle + seed) + 0.03 * math.sin(8 * angle)
            radius_i = radius * wobble
            points.append([round(radius_i * math.cos(angle), 1), round(radius_i * 0.74 * math.sin(angle), 1)])
        points.append(points[0])
        return points
    half = distance_m / 2
    n = max(24, int(half / 90))
    x = y = 0.0
    heading = rng.uniform(-0.3, 0.3)
    going = [[0.0, 0.0]]
    for _ in range(n):
        heading += rng.uniform(-0.18, 0.18)
        step = half / n
        x += step * math.cos(heading)
        y += step * math.sin(heading) * 0.65
        going.append([round(x, 1), round(y, 1)])
    back = [[point[0] + 14, point[1] - 9] for point in reversed(going[:-1])]
    return going + back + [[0.0, 0.0]]


def real_course(distance_m: float, seed: int, sport: str) -> tuple[list[float], list[list[float]]] | None:
    """Out and back along a path long enough for the distance: its first point, and meters east and north of it."""
    def meters(path: dict) -> list[list[float]]:
        (lat, lon), scale = path["points"][0], math.cos(math.radians(path["points"][0][0]))
        return [[(x - lon) * METERS_PER_DEGREE * scale, (y - lat) * METERS_PER_DEGREE] for y, x in path["points"]]

    fitting = [(path, way) for path in PATHS if path["sport"] == sport and sum(map(math.dist, way := meters(path), way[1:])) >= distance_m / 2]
    if not fitting:
        return None
    path, way = fitting[seed % len(fitting)]
    going, left = [way[0]], distance_m / 2
    for here, there in zip(way, way[1:]):
        step = math.dist(here, there)
        if step >= left:
            going.append([here[i] + (there[i] - here[i]) * left / step for i in (0, 1)])
            break
        going.append(there)
        left -= step
    return path["points"][0], [[round(x, 1), round(y, 1)] for x, y in going + going[-2::-1]]


def km_splits_from_segments(segments: list[tuple[str, float, float, int]], seed: int) -> list[dict]:
    """segments: (kind, meters, pace sec/km, hr). Emit 1 km splits."""
    rng = random.Random(seed)
    splits = []
    km_index = 1
    filled = 0.0
    acc_time = 0.0
    acc_hr_time = 0.0
    acc_hr = 0.0
    cursor = 0
    remain_m, remain_kind, remain_pace, remain_hr = 0.0, "", 0.0, 0
    while True:
        if remain_m <= 0:
            if cursor >= len(segments):
                break
            remain_kind, remain_m, remain_pace, remain_hr = segments[cursor]
            cursor += 1
        need = 1000 - filled
        take = min(need, remain_m)
        pace = remain_pace + rng.uniform(-1.5, 1.5)
        seconds = take / 1000 * pace
        acc_time += seconds
        acc_hr_time += seconds
        acc_hr += remain_hr * seconds
        filled += take
        remain_m -= take
        if filled >= 999:
            splits.append(
                {
                    "km": km_index,
                    "distanceMeters": 1000,
                    "durationSeconds": round(acc_time, 1),
                    "pacePerKmSeconds": round(acc_time, 1),
                    "hr": round(acc_hr / acc_hr_time) if acc_hr_time else remain_hr,
                    "elevationGain": round(rng.uniform(1, 8), 1),
                }
            )
            km_index += 1
            filled = 0.0
            acc_time = 0.0
            acc_hr = 0.0
            acc_hr_time = 0.0
    if filled > 200:
        splits.append(
            {
                "km": km_index,
                "distanceMeters": round(filled),
                "durationSeconds": round(acc_time, 1),
                "pacePerKmSeconds": round(acc_time / (filled / 1000), 1),
                "hr": round(acc_hr / acc_hr_time) if acc_hr_time else None,
                "elevationGain": round(rng.uniform(0, 4), 1),
            }
        )
    return splits


def series_from_splits(splits: list[dict]) -> list[dict]:
    rows = []
    t = 0.0
    for split in splits:
        duration = float(split.get("durationSeconds") or 0)
        pace = split.get("pacePerKmSeconds")
        hr = split.get("hr") or 0
        steps = max(1, int(duration // 25))
        for step in range(steps):
            wobble = ((step % 5) - 2) * 0.6
            rows.append({"t": round(t, 1), "hr": int(hr + wobble), "pace": pace})
            t += duration / steps
    return rows


def _decimate(points: list[list[float]], limit: int) -> list[list[float]]:
    if len(points) <= limit:
        return points
    last = limit - 1
    return [points[round(i * (len(points) - 1) / last)] for i in range(limit)]


def finish(activity: dict, full: bool) -> dict:
    pace = activity.get("pacePerKmSeconds")
    activity["adjPacePerKmSeconds"] = (
        adjust_pace(pace, activity.get("tempC"), activity.get("dewPointC")) if activity["sport"] == "running" else None
    )
    activity["conditions"] = conditions_label(activity.get("tempC"), activity.get("dewPointC"))
    if activity["sport"] == "running" and pace:
        activity.update(dynamics(pace))
    seed = int(hashlib.sha256(activity["id"].encode()).hexdigest()[:8], 16)
    kind = "loop" if activity["distanceMeters"] > 16000 or activity["sport"] == "cycling" else "out"
    real = real_course(activity["distanceMeters"], seed, activity["sport"])
    if real:
        (activity["startLat"], activity["startLon"]), track = real
        activity["polyline"] = _decimate(track, 240)
    else:
        activity["polyline"] = _decimate(course(activity["distanceMeters"], seed, kind), 100)
    if full and activity.get("splits"):
        activity["series"] = series_from_splits(activity["splits"])
    else:
        activity["series"] = []
    return activity


def run_activity(
    day: date,
    name: str,
    segments: list[tuple[str, float, float, int]],
    *,
    load: float,
    temp: float,
    dew: float,
    label: str,
    aerobic: float,
    reps: list[dict] | None = None,
    full: bool = False,
    vo2: float | None = None,
) -> dict:
    distance = sum(segment[1] for segment in segments)
    moving = sum(segment[1] / 1000 * segment[2] for segment in segments)
    weighted_hr = sum(segment[3] * segment[1] for segment in segments) / distance
    pace = moving / (distance / 1000)
    slug = name.lower().split(",")[0].replace(" ", "-")[:28]
    activity = {
        "id": f"run-{day.isoformat()}-{slug}",
        "sport": "running",
        "date": day.isoformat(),
        "name": name,
        "distanceMeters": round(distance),
        "durationSeconds": round(moving),
        "pacePerKmSeconds": round(pace, 1),
        "avgHr": round(weighted_hr),
        "maxHr": max(segment[3] for segment in segments) + 4,
        "avgPower": round(420 - pace * 0.55),
        "trainingLoad": load,
        "trainingEffectLabel": label,
        "aerobicTe": aerobic,
        "anaerobicTe": 0.6 if reps else 0.2,
        "elevationGain": round(distance / 1000 * 4.5),
        "calories": round(distance / 1000 * 68),
        "tempC": temp,
        "dewPointC": dew,
        "humidityPct": 62,
        "windKph": 9,
        "splits": km_splits_from_segments(segments, day.toordinal()),
        "reps": reps or [],
        "vo2max": vo2,
        "source": "sample",
    }
    return finish(activity, full)


def easy(day: date, km: float, pace: float, hr: int, load: float, temp: float, dew: float, name: str = "Easy aerobic", full: bool = False, vo2: float | None = None) -> dict:
    return run_activity(
        day,
        name,
        [("easy", km * 1000, pace, hr)],
        load=load,
        temp=temp,
        dew=dew,
        label="Base",
        aerobic=3.1,
        full=full,
        vo2=vo2,
    )


def ride(day: date, km: float, hours: float, power: int, norm: int, hr: int, load: float, temp: float, name: str = "Endurance ride") -> dict:
    return finish(
        {
            "id": f"ride-{day.isoformat()}",
            "sport": "cycling",
            "date": day.isoformat(),
            "name": name,
            "distanceMeters": round(km * 1000),
            "durationSeconds": round(hours * 3600),
            "pacePerKmSeconds": None,
            "avgHr": hr,
            "maxHr": hr + 18,
            "avgPower": power,
            "normPower": norm,
            "trainingLoad": load,
            "trainingEffectLabel": "Base",
            "aerobicTe": 3.0,
            "anaerobicTe": 0.1,
            "elevationGain": round(km * 6),
            "calories": round(hours * 620),
            "tempC": temp,
            "dewPointC": temp - 6,
            "humidityPct": 58,
            "windKph": 12,
            "cadence": 86,
            "splits": [],
            "reps": [],
            "source": "sample",
        },
        full=False,
    )


def threshold(day: date, temp: float, dew: float, load: float = 146, full: bool = False, vo2: float | None = None) -> dict:
    work_pace = 252
    float_pace = 300
    easy_pace = 312
    segments = [("warmup", 2500, easy_pace, 138)]
    reps = [{"kind": "warmup", "label": "Warmup", "distanceMeters": 2500, "pacePerKmSeconds": easy_pace, "hr": 138}]
    for index in range(1, 6):
        segments.append(("work", 1200, work_pace, 168))
        segments.append(("float", 400, float_pace, 152))
        reps.append({"kind": "work", "label": f"Rep {index}", "distanceMeters": 1200, "pacePerKmSeconds": work_pace, "hr": 168})
        reps.append({"kind": "float", "label": f"Float {index}", "distanceMeters": 400, "pacePerKmSeconds": float_pace, "hr": 152})
    segments.append(("cooldown", 1500, easy_pace, 142))
    reps.append({"kind": "cooldown", "label": "Cooldown", "distanceMeters": 1500, "pacePerKmSeconds": easy_pace, "hr": 142})
    return run_activity(
        day,
        "Threshold 5 x 1.2 km",
        segments,
        load=load,
        temp=temp,
        dew=dew,
        label="Threshold",
        aerobic=4.1,
        reps=reps,
        full=full,
        vo2=vo2,
    )


def long_run(day: date, km: int, temp: float, dew: float, load: float, fast_finish: bool, full: bool, vo2: float | None = None) -> dict:
    segments = []
    steady = km - (8 if fast_finish else 0)
    for _ in range(steady):
        segments.append(("easy", 1000, 305, 146))
    if fast_finish:
        paces = [292, 284, 276, 270, 264, 258, 252, 248]
        hrs = [154, 158, 160, 163, 166, 168, 170, 172]
        for pace, hr in zip(paces, hrs):
            segments.append(("finish", 1000, pace, hr))
    name = "Long run, fast finish" if fast_finish else "Long run"
    return run_activity(
        day,
        name,
        segments,
        load=load,
        temp=temp,
        dew=dew,
        label="Tempo" if fast_finish else "Base",
        aerobic=3.7 if fast_finish else 3.4,
        full=full,
        vo2=vo2,
    )


def seasonal_temp(day: date, rng: random.Random) -> tuple[float, float]:
    # July warm, November cool. No city attached.
    start = date(2026, 7, 1)
    span = max(1, (date(2026, 11, 15) - start).days)
    cool = (day - start).days / span
    temp = 24 - 15 * cool + rng.uniform(-1.5, 1.5)
    dew = temp - rng.uniform(4, 8)
    return round(temp, 1), round(dew, 1)


def build_activities() -> list[dict]:
    rng = random.Random(34)
    activities: list[dict] = []
    day = date(2026, 7, 1)
    while day <= date(2026, 11, 5):
        if day >= date(2026, 11, 2):
            day += timedelta(days=1)
            continue
        monday = day - timedelta(days=day.weekday())
        phase = "build"
        if monday < date(2026, 8, 3):
            phase = "base"
        if monday == date(2026, 9, 14):
            phase = "spike"
        elif monday == date(2026, 9, 21):
            phase = "backoff"
        elif monday == date(2026, 10, 19):
            phase = "sick"
        weekday = day.weekday()
        temp, dew = seasonal_temp(day, rng)
        full = day >= date(2026, 10, 20)
        vo2 = None
        if weekday == 1:
            vo2 = round(54.8 + (day - date(2026, 7, 1)).days / 128 * 2.0, 1)
        if phase == "sick":
            if weekday == 0:
                activities.append(easy(day, 6, 338, 158, 42, temp, dew, name="Easy, heavy legs", full=full, vo2=vo2))
            elif weekday == 2:
                activities.append(ride(day, 28, 1.1, 150, 158, 118, 30, temp, name="Spin"))
            elif weekday == 5:
                activities.append(easy(day, 8, 328, 144, 40, temp, dew, name="Recovery jog", full=full))
            day += timedelta(days=1)
            continue
        if phase == "backoff":
            if weekday == 0:
                activities.append(easy(day, 8, 318, 138, 38, temp, dew, full=full))
            elif weekday == 3:
                activities.append(easy(day, 8, 316, 136, 36, temp, dew, name="Recovery jog", full=full))
            elif weekday == 5:
                activities.append(long_run(day, 16, temp, dew, 90, False, full))
            day += timedelta(days=1)
            continue
        if weekday == 0:
            km = 12 if phase == "base" else 14
            if phase == "spike":
                km = 16
            activities.append(easy(day, km, 308 if phase != "spike" else 300, 142, 64 if phase != "spike" else 86, temp, dew, full=full, vo2=vo2))
        elif weekday == 1:
            if phase == "spike":
                activities.append(threshold(day, temp, dew, load=178, full=full, vo2=vo2))
            else:
                activities.append(threshold(day, temp, dew, load=132 if phase == "base" else 146, full=full, vo2=vo2))
        elif weekday == 2:
            km = 42 if phase != "spike" else 55
            activities.append(ride(day, km, 1.55 if phase != "spike" else 1.9, 188, 202, 130, 58 if phase != "spike" else 78, temp))
        elif weekday == 3:
            if phase == "spike":
                activities.append(threshold(day, temp, dew, load=160, full=full))
            else:
                activities.append(easy(day, 10, 312, 138, 50, temp, dew, name="Easy shakeout", full=full))
        elif weekday == 4 and phase == "spike":
            activities.append(easy(day, 14, 290, 156, 130, temp, dew, name="Steady", full=full))
        elif weekday == 5:
            distance = 20 if phase == "base" else 24
            fast = phase != "base" and monday >= date(2026, 8, 3) and monday.day % 2 == 0
            if phase == "spike":
                distance = 32
                fast = True
            activities.append(
                long_run(
                    day,
                    distance,
                    temp,
                    dew,
                    150 if phase == "base" else (310 if phase == "spike" else 178),
                    fast,
                    full or (fast and day >= date(2026, 9, 1)),
                    vo2,
                )
            )
        elif weekday == 6 and phase != "base":
            activities.append(easy(day, 8, 318, 136, 36, temp, dew, name="Recovery jog", full=full))
        day += timedelta(days=1)

    # A warm day where the watch pace is slow and the adjustment matters.
    hot_day = date(2026, 8, 13)
    activities = [item for item in activities if item["date"] != hot_day.isoformat()]
    activities.append(easy(hot_day, 12, 322, 154, 78, 28.0, 19.0, name="Easy, warm air", full=True))

    # Current week, written by hand so the Friday call has a real week behind it.
    activities.extend(
        [
            easy(date(2026, 11, 2), 14, 306, 141, 70, 9.0, 4.0, full=True, vo2=56.8),
            threshold(date(2026, 11, 3), 11.0, 5.0, load=148, full=True, vo2=56.8),
            ride(date(2026, 11, 4), 48, 1.6, 192, 208, 129, 60, 10.0),
            easy(date(2026, 11, 5), 10, 314, 138, 48, 8.0, 3.0, name="Easy shakeout", full=True, vo2=56.9),
        ]
    )
    # Signature long run on the previous Saturday.
    activities = [item for item in activities if item["date"] != "2026-10-31"]
    activities.append(long_run(date(2026, 10, 31), 26, 8.5, 3.5, 186, True, True, 56.7))
    activities.sort(key=lambda item: item["date"])
    return activities


def build_physiology(activities: list[dict]) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    rng = random.Random(7)
    health_rng = random.Random(11)
    sleep_rows = []
    wellness_rows = []
    vo2_rows = []
    predictions = []
    bad = {date(2026, 10, 18), date(2026, 10, 19)}
    day = date(2026, 7, 1)
    while day <= AS_OF:
        progress = (day - date(2026, 7, 1)).days / 128
        if day in bad:
            total = 5.1 * 3600
            score = 54 if day.day == 18 else 49
            recovery = 38 if day.day == 18 else 33
            rhr = 54 if day.day == 18 else 59
            hrv = 46
            stress = 51
        else:
            total = rng.uniform(6.7, 8.0) * 3600
            score = rng.randint(74, 86)
            recovery = rng.randint(70, 84)
            rhr = rng.choice([45, 46, 46, 47, 47, 48])
            hrv = rng.randint(62, 74)
            stress = rng.randint(18, 32)
        deep = total * 0.16
        rem = total * 0.22
        awake = total * 0.07
        light = max(0, total - deep - rem - awake)
        sleep_rows.append(
            {
                "date": day.isoformat(),
                "totalSleepSeconds": round(total),
                "deepSleepSeconds": round(deep),
                "lightSleepSeconds": round(light),
                "remSleepSeconds": round(rem),
                "awakeSeconds": round(awake),
                "overallScore": score,
                "recoveryScore": recovery,
                "qualityScore": max(40, score - 3),
                "durationScore": max(40, score - 1),
                "avgRespiration": round(rng.uniform(13.6, 15.1), 1),
            }
        )
        if day in bad:
            battery_end = 28 if day.day == 19 else 36
            charged = 22
            drained = 84
            spo2 = 94
            spo2_low = 90
            water = 1400
        else:
            battery_end = health_rng.randint(52, 84)
            charged = health_rng.randint(40, 72)
            drained = health_rng.randint(46, 78)
            spo2 = health_rng.choice([96, 96, 97, 97, 98])
            spo2_low = spo2 - health_rng.choice([3, 4, 5])
            water = health_rng.randint(1900, 3200)
        wellness_rows.append(
            {
                "date": day.isoformat(),
                "restingHeartRate": rhr,
                "minHeartRate": max(40, rhr - 3),
                "maxHeartRate": 168 if day.weekday() in {1, 5} else 154,
                "hrv": hrv,
                "hrvWeeklyAvg": 58 if day in bad else 67,
                "hrvStatus": "LOW" if day in bad else "BALANCED",
                "avgStress": stress,
                "maxStress": min(100, stress + 28),
                "steps": 2800 if day == AS_OF else rng.randint(7000, 14000),
                "bodyBatteryCharged": charged,
                "bodyBatteryDrained": drained,
                "bodyBatteryLatest": battery_end,
                "bodyBatteryEnd": battery_end,
                "spo2Avg": spo2,
                "spo2Low": spo2_low,
                "hydrationMl": water,
                "hydrationGoalMl": 2800,
                "fitnessAge": round(33.4 - progress * 2.4, 1),
                "chronologicalAge": 42,
            }
        )
        if day.weekday() == 0:
            value = round(54.6 + progress * 2.2 + rng.uniform(-0.15, 0.15), 1)
            vo2_rows.append({"date": day.isoformat(), "value": value})
            marathon = int(round(10840 - progress * 370))
            predictions.append(
                {
                    "date": day.isoformat(),
                    "marathon": marathon,
                    "half": int(round(marathon * (0.5**1.06))),
                    "tenK": int(round(marathon * ((10 / 42.195) ** 1.06))),
                    "fiveK": int(round(marathon * ((5 / 42.195) ** 1.06))),
                }
            )
        day += timedelta(days=1)
    return sleep_rows, wellness_rows, vo2_rows, predictions


def prior_loads() -> list[dict]:
    """Flat preload so July does not open with a fake ramp from zero."""
    rows = []
    day = date(2026, 4, 1)
    while day <= date(2026, 6, 30):
        rows.append({"date": day.isoformat(), "load": 66})
        day += timedelta(days=1)
    return rows


def pr_weeks() -> list[dict]:
    miles = [34, 40, 44, 47, 50, 45, 52, 55, 48, 58, 54, 42, 36]
    ctls = [52, 56, 60, 64, 68, 69, 72, 75, 76, 79, 78, 74, 71]
    start = date(2024, 1, 1)
    start = start - timedelta(days=start.weekday())
    rows = []
    for index, (mile, ctl) in enumerate(zip(miles, ctls)):
        week = start + timedelta(days=7 * index)
        rows.append({"week": week.isoformat(), "miles": mile, "ctl": ctl})
    return rows


def notes(activities: list[dict]) -> list[dict]:
    long_run_row = next(item for item in activities if item["date"] == "2026-10-31")
    splits = long_run_row["splits"]
    last = splits[-5:]
    last_pace = sum(split["pacePerKmSeconds"] for split in last) / len(last)
    from app.domain.format import fmt_pace_mi

    return [
        {
            "id": "note-oct-20",
            "date": "2026-10-20",
            "title": "Two bad nights, then easy",
            "body": "Recovery was 38 and then 33. Resting heart rate hit 56. Tuesday's threshold came out. The next runs stayed short until it came back down.",
            "kind": "note",
            "starred": True,
            "sample": True,
            "createdAt": "2026-10-20T13:10:00+00:00",
        },
        {
            "id": "note-oct-31",
            "date": "2026-10-31",
            "title": "Fast finish stayed controlled",
            "body": f"Last 5 km averaged {fmt_pace_mi(last_pace)} per mile. Heart rate climbed, it did not spike. This is the kind of long run that builds endurance without pretending the race is tomorrow.",
            "kind": "note",
            "starred": False,
            "sample": True,
            "createdAt": "2026-10-31T18:05:00+00:00",
        },
    ]


def build() -> dict:
    activities = build_activities()
    sleep_rows, wellness_rows, vo2_rows, predictions = build_physiology(activities)
    return {
        "asOf": AS_OF.isoformat(),
        "athlete": {
            "name": "Sample athlete", "currentAge": 42, "goalMarathonSeconds": 14400,
            "bqTargets": {"18-34": 12000, "35-39": 12300, "40-44": 12600},
            "bqCutoffBufferSeconds": 300, "triathlonGoal": "Sample triathlon",
            "prMarathonSeconds": 15000, "prHalfSeconds": None,
            "prDate": "2024", "prRaceName": "Example Marathon",
            "prBuildStart": "2024-01-01", "prBuildEnd": "2024-03-31",
            "timezone": "UTC", "races": [], "primaryRaceId": None,
            "forecastLocation": None, "forecastLocationMode": "disabled", "forecastWindow": "morning",
        },
        "activities": activities,
        "sleep": sleep_rows,
        "wellness": wellness_rows,
        "vo2": vo2_rows,
        "predictions": predictions,
        "priorLoads": prior_loads(),
        "prBuildWeeks": pr_weeks(),
        "notes": notes(activities),
        "sync": {},
        "garminLoad": [],
    }


def main() -> None:
    payload = build()
    OUT.write_text(json.dumps(payload), encoding="utf-8")
    from app.services.views import load_view, today_view
    from app.store.memory import Snapshot

    snap = Snapshot(payload, sample=True)
    today = today_view(snap)
    load = load_view(snap, 140)
    print(f"wrote {OUT} activities={len(payload['activities'])}")
    print("headline:", today["headline"])
    print("load:", today["load"])
    print("phase:", today["phase"]["name"], today["phase"]["description"])
    print("flags:", [(flag["date"], flag["metric"]) for flag in load["flags"]])
    acwr = [row["acwr"] for row in load["series"] if row.get("acwr")]
    print("acwr max", max(acwr), "min", min(acwr))


if __name__ == "__main__":
    main()
