"""Map documented Personal API units into the lab's canonical units.

Garmin's Personal API Swagger defines distance/elevation in meters, duration
in seconds, speed in m/s, stride/vertical oscillation in cm and contact time
in ms. Magnitude is not a unit discriminator for these API responses.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

from app.domain.splits import splits_from_points
from app.domain.weather import adjust_pace, conditions_label, dew_point_c

ACTIVITY_MAPPING_VERSION = 2
# Official units, read as inert JSON schema from Garmin's public Swagger bundle:
# https://developer.garmin.com/component---src-pages-gc-developer-program-personal-swagger-docs-js-715115a6210d45afc282.js
WEATHER_VERSION = 2
# How a route is read from the original recording. Raise it to ask again for every session that still has none.
RECORDING_VERSION = 2
WEATHER_FIELDS = ("tempC", "humidityPct", "dewPointC", "windKph", "precipitationMm", "conditions", "adjPacePerKmSeconds")
CANONICAL_UNIT_FIELDS = ("distanceMeters", "durationSeconds", "pacePerKmSeconds", "elevationGain", "strideLengthM")


def normalize_cached_activity(activity: dict) -> dict:
    """Repair only the known pre-versioned Personal API stride-unit defect.

    The old mapper sometimes already converted cm to m. The >10 threshold is a
    compatibility heuristic for that mapper, not an official Garmin unit bound.
    Other historical units are ambiguous and require a fresh API summary.
    """
    normalized = dict(activity)
    if activity.get("source") != "garmin-personal-api" or activity.get("mappingVersion") is not None or activity.get("strideLengthUnit") == "m":
        return normalized
    stride = activity.get("strideLengthM")
    if type(stride) in {int, float} and math.isfinite(stride) and stride > 10:
        normalized["strideLengthM"] = stride / 100
        normalized["strideLengthUnit"] = "m"
    return normalized


def activity_patch(activity: dict) -> dict:
    patch = {key: value for key, value in activity.items() if value not in (None, "", [])}
    if activity.get("mappingVersion") == ACTIVITY_MAPPING_VERSION:
        # A current official summary authoritatively replaces old unit values,
        # including unknown/null metrics. Optional enrichment stays untouched.
        for key in CANONICAL_UNIT_FIELDS:
            if key in activity:
                patch[key] = activity[key]
    if (activity.get("weather") or {}).get("version") == WEATHER_VERSION:
        # A complete, successful weather replacement may clear missing fields;
        # do not retain humidity/pace from a different time or location.
        for key in WEATHER_FIELDS:
            if key in activity:
                patch[key] = activity[key]
    return patch


def _num(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _type_key(value) -> str:
    if isinstance(value, dict):
        return str(value.get("typeKey") or value.get("type_key") or "").lower()
    return str(value or "").lower()


def sport_from_type(type_key: str) -> str:
    key = type_key.lower()
    if "run" in key or key in {"trail_running", "treadmill_running", "track_running"}:
        return "running"
    if "cycl" in key or "bik" in key or key in {"virtual_ride", "gravel_cycling"}:
        return "cycling"
    if "swim" in key:
        return "swimming"
    return "other"


def _date_from_activity(raw: dict) -> str:
    for key in ("startTimeLocal", "startTimeGMT", "beginTimestamp"):
        value = raw.get(key)
        if isinstance(value, str) and len(value) >= 10 and value[4] == "-":
            return value[:10]
        number = _num(value)
        if number:
            if number > 1e12:
                number = number / 1000
            return datetime.fromtimestamp(number, tz=timezone.utc).strftime("%Y-%m-%d")
    return ""



def activity_start_utc(raw: dict) -> str | None:
    """Use an absolute Garmin instant, never interpret a naive local clock.

    A GMT field is defined as UTC even when its ISO text lacks a suffix.
    Offset-bearing local timestamps disambiguate DST folds; a plain local
    timestamp cannot, and is deliberately insufficient for weather matching.
    """
    for key in ("startTimeGMT", "beginTimestamp", "startTimeLocal"):
        value = raw.get(key)
        parsed = None
        try:
            if key == "beginTimestamp" and value is not None and not isinstance(value, bool):
                number = float(value)
                if math.isfinite(number):
                    parsed = datetime.fromtimestamp(number / 1000 if abs(number) >= 1e11 else number, tz=timezone.utc)
            elif isinstance(value, str) and len(value) >= 19:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc) if key == "startTimeGMT" else None
            if parsed is not None and 1970 <= parsed.year <= 2100:
                return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    return None


def _coordinate(raw: dict, primary: str, alternate: str, bound: int) -> float | None:
    value = _num(raw.get(primary) if raw.get(primary) is not None else raw.get(alternate))
    return value if value is not None and math.isfinite(value) and -bound <= value <= bound else None

def _duration_seconds(raw) -> float | None:
    return _num(raw)


def map_activity_summary(raw: dict) -> dict | None:
    activity_id = raw.get("activityId") or raw.get("activity_id")
    if not activity_id:
        return None
    distance_raw = _num(raw.get("distance") if raw.get("distance") is not None else raw.get("distanceMeters"))
    distance_m = distance_raw
    speed_raw = _num(raw.get("averageSpeed") if raw.get("averageSpeed") is not None else raw.get("avgSpeed"))
    speed = speed_raw
    pace = round(1000.0 / speed, 1) if speed and speed > 0 else None
    type_key = _type_key(raw.get("activityType") or raw.get("activityTypeKey"))
    elev_raw = _num(raw.get("elevationGain"))
    elevation = elev_raw
    stride_raw = _num(raw.get("avgStrideLength"))
    stride = stride_raw / 100.0 if stride_raw is not None else None
    sport = sport_from_type(type_key)
    return {
        "id": str(int(activity_id)),
        "garminId": int(activity_id),
        "sport": sport,
        "typeKey": type_key,
        "date": _date_from_activity(raw),
        "startedAtUtc": activity_start_utc(raw),
        "startTimeLocal": raw.get("startTimeLocal"),
        "name": raw.get("activityName") or raw.get("name") or sport.title(),
        "durationSeconds": _duration_seconds(raw.get("duration") or raw.get("durationSeconds")),
        "distanceMeters": distance_m,
        "avgHr": _int(raw.get("averageHR") if raw.get("averageHR") is not None else raw.get("avgHr")),
        "maxHr": _int(raw.get("maxHR") if raw.get("maxHR") is not None else raw.get("maxHr")),
        "avgPower": _num(raw.get("avgPower") if raw.get("avgPower") is not None else raw.get("averagePower")),
        "normPower": _num(raw.get("normPower") or raw.get("normalizedPower")),
        "cadence": _num(raw.get("averageRunningCadenceInStepsPerMinute") or raw.get("avgRunCadence") or raw.get("averageCadence")),
        "groundContactMs": _num(raw.get("avgGroundContactTime")),
        "strideLengthM": stride,
        "strideLengthUnit": "m",
        "verticalOscCm": _num(raw.get("avgVerticalOscillation")),
        "verticalRatio": _num(raw.get("avgVerticalRatio")),
        "aerobicTe": _num(raw.get("aerobicTrainingEffect")),
        "anaerobicTe": _num(raw.get("anaerobicTrainingEffect")),
        "trainingLoad": _num(raw.get("activityTrainingLoad")),
        # Garmin's per-run VO2 max estimate. The dedicated VO2 feed is not
        # available on this connection, so the activity itself is the source.
        "vo2max": _vo2(raw),
        "trainingEffectLabel": raw.get("trainingEffectLabel") or "",
        "elevationGain": elevation,
        "calories": _num(raw.get("calories")),
        "startLat": _coordinate(raw, "startLatitude", "startingLatitude", 90),
        "startLon": _coordinate(raw, "startLongitude", "startingLongitude", 180),
        "pacePerKmSeconds": pace if sport == "running" else pace,
        "tempC": None,
        "dewPointC": None,
        "humidityPct": None,
        "windKph": None,
        "conditions": None,
        "splits": [],
        "reps": [],
        "series": [],
        "polyline": [],
        "source": "garmin-personal-api",
        "mappingVersion": ACTIVITY_MAPPING_VERSION,
    }


def _int(value):
    number = _num(value)
    if number is None:
        return None
    return int(round(number))


def apply_weather(activity: dict, temp_c, humidity, wind_kph=None, precip_mm=None) -> dict:
    dew = dew_point_c(temp_c, humidity)
    activity["tempC"] = temp_c
    activity["humidityPct"] = humidity
    activity["dewPointC"] = dew
    activity["windKph"] = wind_kph
    activity["precipitationMm"] = precip_mm
    activity["conditions"] = conditions_label(temp_c, dew, precip_mm)
    if activity.get("sport") == "running":
        activity["adjPacePerKmSeconds"] = adjust_pace(activity.get("pacePerKmSeconds"), temp_c, dew)
    else:
        activity["adjPacePerKmSeconds"] = None
    return activity


def map_splits(payload) -> list[dict]:
    if not payload:
        return []
    laps = payload
    if isinstance(payload, dict):
        laps = payload.get("lapDTOs") or payload.get("splitSummaries") or payload.get("splits") or []
    rows = []
    for index, lap in enumerate(laps, start=1):
        if not isinstance(lap, dict):
            continue
        distance = _num(lap.get("distance") or lap.get("distanceMeters"))
        duration = _duration_seconds(lap.get("duration") or lap.get("durationSeconds") or lap.get("elapsedDuration"))
        speed = _num(lap.get("averageSpeed") or lap.get("avgSpeed"))
        pace = None
        if speed and speed > 0:
            pace = round(1000.0 / speed, 1)
        elif distance and duration and distance > 0:
            pace = round(duration / (distance / 1000.0), 1)
        rows.append(
            {
                "km": index,
                "distanceMeters": distance,
                "durationSeconds": duration,
                "pacePerKmSeconds": pace,
                "hr": _int(lap.get("averageHR") or lap.get("avgHr")),
                "elevationGain": _num(lap.get("elevationGain")),
            }
        )
    return rows


def map_details_track(payload) -> tuple[list[list[float]], list[dict]]:
    """Return a local-meter polyline and a decimated HR/pace series."""
    if not isinstance(payload, dict):
        return [], []
    points = []
    geo = payload.get("geoPolylineDTO") or payload.get("geoPolyline") or {}
    raw_points = geo.get("polyline") if isinstance(geo, dict) else None
    if isinstance(raw_points, list):
        for point in raw_points:
            if isinstance(point, dict) and point.get("lat") is not None and point.get("lon") is not None:
                points.append((float(point["lat"]), float(point["lon"])))
            elif isinstance(point, (list, tuple)) and len(point) >= 2:
                points.append((float(point[0]), float(point[1])))
    series = _series_from_metrics(payload)
    if not points and series:
        points = [(row["lat"], row["lon"]) for row in series if row.get("lat") is not None and row.get("lon") is not None]
    polyline = _to_local_meters(_decimate_pairs(points, 180))
    return polyline, _decimate_series(series, 240)


def add_route(activity: dict, points: list[tuple[float, float]]) -> None:
    """Keep a route with the point it is measured from, so the line always lands on its streets."""
    polyline = _to_local_meters(_decimate_pairs(points, 180))
    if polyline:
        activity["polyline"] = polyline
        activity["routeStart"] = [round(degrees, 6) for degrees in points[0]]


def splits_from_details(payload) -> list[dict]:
    """Per-kilometre splits from full-resolution detail samples.

    Garmin's split and lap endpoints return 404 on this connection, so splits
    come from the samples' running distance and moving time instead.
    """
    if not isinstance(payload, dict):
        return []
    descriptors = payload.get("metricDescriptors") or []
    metrics = payload.get("activityDetailMetrics") or []
    index = {item.get("key"): item.get("metricsIndex") for item in descriptors if isinstance(item, dict) and item.get("metricsIndex") is not None}
    if "sumDistance" not in index:
        return []
    clock = next((key for key in ("sumMovingDuration", "sumDuration", "sumElapsedDuration") if key in index), None)
    if clock is None:
        return []

    def value(values: list, key: str):
        slot = index.get(key)
        return _num(values[slot]) if slot is not None and slot < len(values) else None

    points = []
    for sample in metrics:
        values = sample.get("metrics") if isinstance(sample, dict) else None
        if isinstance(values, list):
            points.append((value(values, "sumDistance"), value(values, clock), value(values, "directHeartRate"), value(values, "directElevation")))
    return splits_from_points(points)


def _series_from_metrics(payload: dict) -> list[dict]:
    descriptors = payload.get("metricDescriptors") or []
    metrics = payload.get("activityDetailMetrics") or []
    if not descriptors or not metrics:
        return []
    index = {}
    for item in descriptors:
        key = item.get("key")
        if key is not None and item.get("metricsIndex") is not None:
            index[key] = item["metricsIndex"]
    rows = []
    for sample in metrics:
        values = sample.get("metrics") if isinstance(sample, dict) else None
        if not isinstance(values, list):
            continue

        def pick(*keys):
            for key in keys:
                slot = index.get(key)
                if slot is None or slot >= len(values):
                    continue
                number = _num(values[slot])
                if number is not None:
                    return number
            return None

        speed = pick("directSpeed", "sumSpeed", "speed")
        pace = round(1000.0 / speed, 1) if speed and speed > 0 else None
        rows.append(
            {
                "t": pick("directTimestamp", "sumElapsedDuration", "sumMovingDuration") or 0,
                "hr": pick("directHeartRate", "directHeartRate"),
                "pace": pace,
                "lat": pick("directLatitude", "latitude"),
                "lon": pick("directLongitude", "longitude"),
            }
        )
    return rows


def _decimate_pairs(points: list[tuple[float, float]], limit: int) -> list[tuple[float, float]]:
    if len(points) <= limit:
        return points
    # Both ends stay: a loop has to close.
    return [points[round(i * (len(points) - 1) / (limit - 1))] for i in range(limit)]


def _decimate_series(rows: list[dict], limit: int) -> list[dict]:
    if len(rows) <= limit:
        cleaned = []
        for row in rows:
            cleaned.append({"t": row.get("t") or 0, "hr": row.get("hr"), "pace": row.get("pace")})
        return cleaned
    step = len(rows) / limit
    output = []
    for i in range(limit):
        row = rows[int(i * step)]
        output.append({"t": row.get("t") or 0, "hr": row.get("hr"), "pace": row.get("pace")})
    return output


def _to_local_meters(points: list[tuple[float, float]]) -> list[list[float]]:
    if len(points) < 2:
        return []
    import math

    lat0, lon0 = points[0]
    lat_scale = 111_320.0
    lon_scale = 111_320.0 * math.cos(math.radians(lat0))
    output = []
    for lat, lon in points:
        output.append([round((lon - lon0) * lon_scale, 1), round((lat - lat0) * lat_scale, 1)])
    return output


def map_sleep_record(raw: dict) -> dict | None:
    date = raw.get("calendarDate") or raw.get("date")
    if not date:
        return None
    scores = raw.get("sleepScores") or {}
    deep = _num(raw.get("deepSleepSeconds")) or 0
    light = _num(raw.get("lightSleepSeconds")) or 0
    rem = _num(raw.get("remSleepSeconds")) or 0
    total = raw.get("totalSleepSeconds")
    if total is None:
        total = deep + light + rem
    timing = {}
    for source, target in (("sleepStartTimestampGMT", "sleepStartUtc"), ("sleepEndTimestampGMT", "sleepEndUtc")):
        instant = activity_start_utc({"beginTimestamp": raw.get(source)})
        if instant:
            timing[target] = instant
    return {
        "date": str(date)[:10],
        **timing,
        "totalSleepSeconds": _num(total),
        "deepSleepSeconds": deep,
        "lightSleepSeconds": light,
        "remSleepSeconds": rem,
        "awakeSeconds": _num(raw.get("awakeSleepSeconds") or raw.get("awakeSeconds")),
        "overallScore": _int(scores.get("overall") if isinstance(scores.get("overall"), (int, float)) else _score(scores, "overall")),
        "recoveryScore": _int(_score(scores, "recovery")),
        "qualityScore": _int(_score(scores, "quality")),
        "durationScore": _int(_score(scores, "duration")),
        "avgRespiration": _num(raw.get("averageRespirationValue") or raw.get("avgSleepRespiration") or raw.get("averageRespiration")),
    }


def _score(scores: dict, name: str):
    if not isinstance(scores, dict):
        return None
    direct = scores.get(f"{name}Score")
    if direct is not None and not isinstance(direct, dict):
        return direct
    nested = scores.get(name)
    if isinstance(nested, dict):
        return nested.get("value") or nested.get("score")
    return nested if not isinstance(nested, dict) else None


def map_wellness(summary: dict | None, hrv: dict | None) -> dict | None:
    date = None
    if summary:
        date = summary.get("calendarDate") or summary.get("date")
    if hrv and not date:
        date = hrv.get("calendarDate") or hrv.get("date")
    if not date:
        return None
    summary = summary or {}
    hrv = hrv or {}
    battery = _body_battery_fields(summary)
    # Garmin's current daily summary nests these (heartRate.restingValue,
    # stress.avgLevel, movement.steps); older payloads had them at the top.
    heart = summary.get("heartRate") if isinstance(summary.get("heartRate"), dict) else {}
    stress = summary.get("stress") if isinstance(summary.get("stress"), dict) else {}
    movement = summary.get("movement") if isinstance(summary.get("movement"), dict) else {}

    def first(*values):
        return next((value for value in values if value is not None), None)
    return {
        "date": str(date)[:10],
        "totalDailyCalories": _num((summary.get("calories") or {}).get("burnedTotal")) if isinstance(summary.get("calories"), dict) else _num(summary.get("totalKilocalories")),
        "activeDailyCalories": _num((summary.get("calories") or {}).get("burnedActive")) if isinstance(summary.get("calories"), dict) else _num(summary.get("activeKilocalories")),
        "restingDailyCalories": _num((summary.get("calories") or {}).get("burnedResting")) if isinstance(summary.get("calories"), dict) else _num(summary.get("bmrKilocalories")),
        "restingHeartRate": _int(first(summary.get("restingHeartRate"), heart.get("restingValue"))),
        "minHeartRate": _int(first(summary.get("minHeartRate"), heart.get("minValue"))),
        "maxHeartRate": _int(first(summary.get("maxHeartRate"), heart.get("maxValue"))),
        "hrv": _num(hrv.get("lastNightAvg") or hrv.get("hrv") or summary.get("lastNightAvg")),
        "hrvWeeklyAvg": _num(hrv.get("weeklyAvg") or hrv.get("lastSevenDaysAvg") or hrv.get("baseline")),
        "hrvStatus": hrv.get("status") or hrv.get("hrvStatus") or None,
        "avgStress": _int(summary.get("averageStressLevel") or summary.get("avgStress") or stress.get("avgLevel")),
        "maxStress": _int(first(summary.get("maxStressLevel"), stress.get("maxLevel"))),
        "steps": _int(summary.get("totalSteps") or summary.get("steps") or movement.get("steps")),
        # The day's Body Battery peak: how recharged you were after the night.
        "bodyBatteryHigh": _int((summary.get("bodyBattery") or {}).get("maxValue")) if isinstance(summary.get("bodyBattery"), dict) else None,
        **battery,
    }


def _body_battery_fields(raw: dict) -> dict:
    nested = raw.get("bodyBattery") if isinstance(raw.get("bodyBattery"), dict) else {}
    charged = _int(
        raw.get("bodyBatteryChargedValue")
        or raw.get("chargedValue")
        or nested.get("chargedValue")
        or nested.get("charged")
        or raw.get("charged")
    )
    drained = _int(
        raw.get("bodyBatteryDrainedValue")
        or raw.get("drainedValue")
        or nested.get("drainedValue")
        or nested.get("drained")
        or raw.get("drained")
    )
    latest = _int(
        raw.get("bodyBatteryMostRecentValue")
        or raw.get("bodyBatteryLatestValue")
        or raw.get("latestValue")
        or nested.get("latestValue")
        or nested.get("currentLevel")
    )
    end = _int(
        raw.get("bodyBatteryEndOfDayValue")
        or raw.get("endOfDayValue")
        or nested.get("endOfDayValue")
        or nested.get("endOfDay")
    )
    return {
        "bodyBatteryCharged": charged,
        "bodyBatteryDrained": drained,
        "bodyBatteryLatest": latest,
        "bodyBatteryEnd": end or latest,
    }


def map_body_battery_report(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    day = raw.get("calendarDate") or raw.get("date")
    if not day:
        return None
    fields = _body_battery_fields(raw)
    series = raw.get("bodyBatteryValuesArray") or raw.get("bodyBatteryValues") or []
    if fields["bodyBatteryEnd"] is None and isinstance(series, list) and series:
        last = series[-1]
        if isinstance(last, (list, tuple)) and len(last) >= 2:
            fields["bodyBatteryEnd"] = _int(last[1])
        elif isinstance(last, dict):
            fields["bodyBatteryEnd"] = _int(last.get("value") or last.get("level"))
        if fields["bodyBatteryLatest"] is None:
            fields["bodyBatteryLatest"] = fields["bodyBatteryEnd"]
    if not any(fields.values()):
        return None
    return {"date": str(day)[:10], **fields}


def map_spo2(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    day = raw.get("calendarDate") or raw.get("date") or raw.get("reportDate")
    average = raw.get("averageSpO2") or raw.get("avgSpO2") or raw.get("averageSPO2") or raw.get("spO2Average")
    lowest = raw.get("lowestSpO2") or raw.get("lowestSPO2") or raw.get("spO2Low")
    if isinstance(average, dict):
        average = average.get("value") or average.get("avg")
    if isinstance(lowest, dict):
        lowest = lowest.get("value")
    avg_n = _num(average)
    low_n = _num(lowest)
    if not day or (avg_n is None and low_n is None):
        return None
    return {
        "date": str(day)[:10],
        "spo2Avg": _int(avg_n) if avg_n is not None else None,
        "spo2Low": _int(low_n) if low_n is not None else None,
    }


def map_hydration(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    day = raw.get("calendarDate") or raw.get("date")
    ml = _num(raw.get("valueInML") or raw.get("hydrationInML") or raw.get("value"))
    goal = _num(raw.get("goalInML") or raw.get("goal"))
    if not day or ml is None:
        return None
    return {"date": str(day)[:10], "hydrationMl": _int(ml), "hydrationGoalMl": _int(goal)}


def map_fitness_age(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    day = raw.get("calendarDate") or raw.get("date")
    age = raw.get("fitnessAge") or raw.get("combinedFitnessAge")
    if isinstance(age, dict):
        age = age.get("value") or age.get("age")
    age_n = _num(age)
    if not day or age_n is None:
        return None
    return {
        "date": str(day)[:10],
        "fitnessAge": round(age_n, 1),
        "chronologicalAge": _int(raw.get("chronologicalAge")),
    }


def _vo2(raw: dict) -> float | None:
    summary = raw.get("summaryDTO") if isinstance(raw.get("summaryDTO"), dict) else {}
    for source in (raw, summary):
        for key in ("vO2MaxPreciseValue", "vo2MaxPreciseValue", "vO2MaxValue", "vo2MaxValue", "vO2Max", "vo2Max"):
            value = _num(source.get(key))
            # A plausible human range; anything else is a missing or placeholder value.
            if value is not None and 15 <= value <= 95:
                return round(value, 1)
    return None


def vo2_from_activities(activities: list[dict]) -> list[dict]:
    """One reading per day from runs that carry Garmin's own estimate. Nothing is inferred."""
    by_day: dict[str, float] = {}
    for activity in sorted(activities, key=lambda row: (row.get("date") or "", row.get("startTimeLocal") or "")):
        value, day = activity.get("vo2max"), activity.get("date")
        if activity.get("sport") == "running" and day and type(value) in (int, float) and 15 <= value <= 95:
            by_day[str(day)[:10]] = round(float(value), 1)
    return [{"date": day, "value": value} for day, value in sorted(by_day.items())]


def map_vo2(raw: dict) -> dict | None:
    date = raw.get("calendarDate") or raw.get("date")
    value = _num(raw.get("vo2MaxPreciseValue") or raw.get("vo2MaxValue") or raw.get("vo2Max") or raw.get("value"))
    if not date or value is None:
        return None
    sport = str(raw.get("sport") or "RUNNING").upper()
    if sport not in {"RUNNING", "ALL", ""}:
        return None
    return {"date": str(date)[:10], "value": round(value, 1)}


def map_prediction(raw: dict) -> dict | None:
    date = raw.get("calendarDate") or raw.get("date")
    marathon = _num(raw.get("timeMarathon") or raw.get("raceTimeMarathon") or raw.get("marathon"))
    if not date or not marathon:
        return None
    return {
        "date": str(date)[:10],
        "marathon": int(marathon),
        "half": _optional_int(raw.get("timeHalf") or raw.get("raceTimeHalf") or raw.get("half")),
        "tenK": _optional_int(raw.get("time10K") or raw.get("raceTime10K") or raw.get("tenK")),
        "fiveK": _optional_int(raw.get("time5K") or raw.get("raceTime5K") or raw.get("fiveK")),
    }


def _optional_int(value):
    number = _num(value)
    if number is None:
        return None
    return int(number)
