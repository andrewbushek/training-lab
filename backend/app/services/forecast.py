"""Hourly planning guidance. Never infer home or silently select a travel location."""
from __future__ import annotations

import math
import time
from threading import Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import date, datetime, timedelta, timezone
import httpx

_CACHE: dict = {}
_CACHE_LOCK = Lock()

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def planning_location(athlete: dict, activities: list[dict], day: date) -> dict | None:
    mode = athlete.get("forecastLocationMode") or "explicit"
    window = athlete.get("forecastWindow") or "morning"
    if mode == "disabled":
        return None
    if mode == "recent-activity":
        candidates = []
        for activity in activities:
            lat, lon = activity.get("startLat"), activity.get("startLon")
            try:
                age = (day - date.fromisoformat(activity.get("date", ""))).days
                if not (0 <= age <= 7 and valid_coords(lat, lon)):
                    continue
            except (TypeError, ValueError):
                continue
            candidates.append(activity)
        if not candidates:
            return {"unavailable": "No activity GPS location from the last 7 days. Choose your upcoming location in Settings."}
        latest = max(candidates, key=lambda row: (row.get("date", ""), row.get("startedAtUtc") or row.get("startTimeLocal") or ""))
        return {"latitude": latest["startLat"], "longitude": latest["startLon"],
                "label": f"Recent activity GPS · {latest['date']}", "source": "recent-activity",
                "activityDate": latest["date"], "window": window, "earliestStart": athlete.get("forecastEarliestStart")}
    location = athlete.get("forecastLocation")
    return {**location, "source": "explicit", "window": window, "earliestStart": athlete.get("forecastEarliestStart")} if location else None


def valid_coords(lat, lon):
    return (type(lat) in (int, float) and type(lon) in (int, float)
            and math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180)


def _number(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def training_availability(location: dict, sleep_rows: list[dict], day: date, zone: ZoneInfo) -> tuple[int | None, str]:
    explicit = location.get("earliestStart")
    explicit_minutes = None
    if isinstance(explicit, str):
        try:
            h, m = map(int, explicit.split(":"))
            if 0 <= h <= 23 and 0 <= m <= 59:
                explicit_minutes = h * 60 + m
        except (ValueError, TypeError):
            pass
    # One main-sleep observation per recorded day: duplicate imports must not
    # turn a single night into enough evidence for a wake-time estimate.
    by_day = {}
    for row in sleep_rows:
        try:
            recorded_day = date.fromisoformat(row.get("date", ""))
            age = (day - recorded_day).days
            instant = datetime.fromisoformat(str(row.get("sleepEndUtc", "")).replace("Z", "+00:00"))
            if 0 <= age <= 6 and instant.tzinfo is not None:
                local = instant.astimezone(zone)
                # GMT capture and Garmin calendar date should be close even
                # when viewed in another timezone; reject corrupt/stale pairs.
                if abs((local.date() - recorded_day).days) <= 1:
                    by_day[recorded_day] = max(by_day.get(recorded_day, 0), local.hour * 60 + local.minute)
        except (ValueError, TypeError, OverflowError):
            continue
    ends = list(by_day.values())
    observed = None
    if len(ends) >= 3 and max(ends) - min(ends) <= 8 * 60:
        ordered = sorted(ends)
        observed = ordered[math.ceil(.75 * len(ordered)) - 1] + 45
    if observed is None and explicit_minutes is None:
        return None, "Set your earliest training time in Settings. Recent consistent sleep-end times are not available; no wake time is assumed."
    earliest = max(x for x in (observed, explicit_minutes) if x is not None)
    basis = f"Uses {len(ends)} recent sleep-end times (75th percentile) plus 45 minutes" if observed is not None else "Uses your saved earliest training time; sleep timing is unavailable"
    if explicit_minutes is not None and observed is not None:
        basis += ", and never earlier than your saved availability"
    return earliest, basis + ". Times are local to the forecast location; review when traveling."


def forecast(location: dict | None, day: date, sleep_rows: list[dict] | None = None) -> dict:
    if not location:
        return {"status": "not-configured", "message": "Choose an upcoming location or opt in to recent activity GPS in Settings to suggest training times."}
    if location.get("unavailable"):
        return {"status": "location-needed", "message": location["unavailable"]}
    if not valid_coords(location.get("latitude"), location.get("longitude")):
        return {"status": "location-needed", "message": "Choose valid forecast coordinates in Settings."}
    if day < datetime.now(timezone.utc).date() - timedelta(days=1) or day > datetime.now(timezone.utc).date() + timedelta(days=15):
        return {"status": "unavailable", "message": "This plan date is outside the forecast horizon. No historical weather is substituted."}
    try:
        cache_key = (round(location["latitude"], 4), round(location["longitude"], 4), day.isoformat())
        with _CACHE_LOCK:
            cached = _CACHE.get(cache_key)
            if cached and time.monotonic() - cached[0] < (900 if cached[1] else 60):
                data, retrieved_at = cached[1], cached[2]
            else:
                try:
                    data = _fetch(location, day)
                except (httpx.HTTPError, ValueError, TypeError):
                    data = {}
                retrieved_at = datetime.now(timezone.utc).isoformat()
                if len(_CACHE) >= 64:
                    _CACHE.clear()
                _CACHE[cache_key] = (time.monotonic(), data, retrieved_at)
        if not isinstance(data, dict):
            raise ValueError("Malformed forecast")
        hourly = data.get("hourly") or {}
        if not isinstance(hourly, dict):
            raise ValueError("Malformed hourly forecast")
        location_zone = ZoneInfo(data["timezone"])
        earliest, availability_basis = training_availability(location, sleep_rows or [], day, location_zone)
        if earliest is None:
            return {"status": "availability-needed", "message": availability_basis, "timezone": data["timezone"], "locationLabel": location["label"]}
        now_utc = datetime.now(timezone.utc)
        rows = []
        daytime: dict[str, list[dict]] = {}
        window = location.get("window", "morning")
        for i, stamp in enumerate(hourly.get("time") or []):
            if _number(stamp) is None:
                continue
            start_utc = datetime.fromtimestamp(stamp, timezone.utc)
            start = start_utc.astimezone(location_zone)
            def value(key):
                values = hourly.get(key) or []
                return _number(values[i]) if i < len(values) else None
            temp, apparent, rain, wind, code = [value(k) for k in ("temperature_2m", "apparent_temperature", "precipitation_probability", "wind_speed_10m", "weather_code")]
            if temp is not None and apparent is not None and -100 <= temp <= 70 and -120 <= apparent <= 80 and 5 <= start.hour <= 21:
                # Every waking hour, inside the training window or not: the day's
                # heat is part of the picture even when no start is suggested.
                daytime.setdefault(start.date().isoformat(), []).append({
                    "hour": start.strftime("%H:%M"), "temperatureC": temp, "feelsLikeC": apparent, "dewPointC": value("dew_point_2m")})
            if start_utc <= now_utc or not (earliest <= start.hour * 60 + start.minute < (12 if window == "morning" else 22) * 60):
                continue
            if None in (temp, apparent, rain, wind, code) or not (0 <= rain <= 100 and 0 <= wind <= 300 and -100 <= temp <= 70 and -120 <= apparent <= 80 and 0 <= code <= 99) or value("is_day") not in (0, 1):
                continue
            # Conservative exclusions, not a safety guarantee. Do not recommend storms/ice or extreme heat/wind.
            if code in (56, 57, 66, 67, 95, 96, 99) or apparent >= 35 or apparent <= -10 or wind >= 50:
                continue
            score = abs(apparent - 12) + rain * .15 + wind * .2 + (0 if value("is_day") == 1 else 8)
            rows.append({"startLocal": start.isoformat(timespec="minutes"), "endLocal": (start_utc + timedelta(hours=1)).astimezone(location_zone).isoformat(timespec="minutes"),
                         "temperatureC": temp, "feelsLikeC": apparent, "humidityPct": value("relative_humidity_2m"),
                         "dewPointC": value("dew_point_2m"), "precipProbabilityPct": rain, "windKph": wind,
                         "daylight": value("is_day") == 1, "score": round(score, 2),
                         "rationale": f"Feels like {apparent:g} °C; rain chance {rain:g}%; wind {wind:g} km/h. " + ("Daylight." if value("is_day") == 1 else "Before sunrise or after sunset; check visibility.")})
        days = []
        for offset in range(7):
            target = (day + timedelta(days=offset)).isoformat()
            ranked = sorted((row for row in rows if row["startLocal"][:10] == target), key=lambda row: (row["score"], row["startLocal"]))
            chosen = []
            for row in ranked:
                if all(abs((datetime.fromisoformat(row["startLocal"]) - datetime.fromisoformat(other["startLocal"])).total_seconds()) >= 7200 for other in chosen):
                    chosen.append(row)
                if len(chosen) == 2:
                    break
            days.append({"date": target, "suggestedWindows": chosen, "heat": heat_outlook(chosen[0] if chosen else None, daytime.get(target) or []),
                         "message": "Compare these one-hour starts with your schedule and session duration." if chosen else "No suitable complete hourly forecast in this window; check conditions yourself or consider indoors."})
        return {"status": "available" if rows else "unavailable", "provider": "Open-Meteo", "date": day.isoformat(),
                "locationLabel": location["label"], "locationSource": location.get("source", "explicit"),
                "timezone": data.get("timezone", "Location local time"), "window": window, "days": days,
                "retrievedAt": retrieved_at, "availabilityBasis": availability_basis, "earliestStart": f"{earliest // 60:02d}:{earliest % 60:02d}",
                "rankingBasis": "Ranked by feels-like temperature near 12 °C, lower rain probability and wind, with a daylight preference. These are heuristic one-hour options, not medical or safety advice; check the entire session and local alerts.",
                "message": "Assumes you will train at this location. Recent activity GPS is not your home or a prediction of travel. Change location in Settings when moving; recheck near the session."}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError, ZoneInfoNotFoundError):
        return {"status": "unavailable", "provider": "Open-Meteo", "message": "Hourly forecast unavailable; the plan uses training load and recovery only."}


def heat_outlook(best: dict | None, hours: list[dict]) -> dict | None:
    """How hot the day gets and what that costs in pace.

    Uses the hourly forecast at the suggested start and at the day's hottest
    hour, never a daily maximum alone. The pace cost is the same rule this app
    applies to recorded runs (about 0.6% per degree above 15 C, plus 0.3% per
    degree of dew point above 16 C): a planning estimate, not a prescription.
    """
    from app.domain.weather import weather_factor

    if not hours:
        return None
    hottest = max(hours, key=lambda row: row["feelsLikeC"])

    def slowdown(row):
        return round((weather_factor(row["temperatureC"], row.get("dewPointC")) - 1) * 100, 1)

    reference = best or hottest
    feels = reference["feelsLikeC"]
    level = "extreme" if best is None and hottest["feelsLikeC"] >= 35 else "very-hot" if feels >= 32 else "hot" if feels >= 26 else "warm" if feels >= 20 else "mild"
    return {
        "level": level,
        "highC": max(row["temperatureC"] for row in hours), "highFeelsLikeC": hottest["feelsLikeC"], "hottestHour": hottest["hour"],
        "startSlowdownPct": slowdown(best) if best else None, "peakSlowdownPct": slowdown(hottest),
        "basis": "Estimate from the hourly forecast: about 0.6% slower per degree above 15 C plus 0.3% per degree of dew point above 16 C. Individual heat tolerance varies.",
    }


def _fetch(location: dict, day: date) -> dict:
    response = httpx.get(FORECAST_URL, params={
        "latitude": location["latitude"], "longitude": location["longitude"],
        "hourly": "temperature_2m,apparent_temperature,relative_humidity_2m,dew_point_2m,precipitation_probability,wind_speed_10m,weather_code,is_day",
        "timezone": "auto", "timeformat": "unixtime", "start_date": day.isoformat(),
        "end_date": min(day + timedelta(days=6), datetime.now(timezone.utc).date() + timedelta(days=15)).isoformat(),
    }, timeout=3.0, follow_redirects=False)
    response.raise_for_status()
    return response.json()
