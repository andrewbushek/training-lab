"""Activity-location weather matched to the actual start hour in UTC.

Hourly model estimates are not watch observations or minute-level measurements.
UTC query dates and timestamp matching avoid local-date and DST ambiguity.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from app.garmin.client import GarminPersonalApiError, PersonalApiClient, SyncStopped
from app.garmin.map import WEATHER_FIELDS, WEATHER_VERSION, apply_weather

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
RECENT_URL = "https://api.open-meteo.com/v1/forecast"


def weather_input(activity: dict) -> tuple[dict | None, str | None]:
    lat, lon = activity.get("startLat"), activity.get("startLon")
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
           for value in (lat, lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, "missing-location"
    try:
        value = activity.get("startedAtUtc")
        start = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else None
        if start is None or start.tzinfo is None:
            return None, "missing-time"
        start = start.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None, "missing-time"
    return {"latitude": round(lat, 2), "longitude": round(lon, 2),
            "startedAtUtc": start.isoformat().replace("+00:00", "Z")}, None


def weather_is_current(activity: dict) -> bool:
    inputs, _ = weather_input(activity)
    weather = activity.get("weather") or {}
    return bool(inputs and weather.get("version") == WEATHER_VERSION and weather.get("status") == "available"
                and all(weather.get(key) == value for key, value in inputs.items())
                and activity.get("tempC") is not None)


def attach_weather(client: PersonalApiClient, activity: dict, now: datetime | None = None) -> None:
    """One bounded request; mutate measurements only after a valid matching hour."""
    inputs, reason = weather_input(activity)
    if reason:
        activity["weatherLookup"] = {"status": reason}
        return
    start = datetime.fromisoformat(inputs["startedAtUtc"].replace("Z", "+00:00"))
    now = now or datetime.now(timezone.utc)
    if start > now:
        activity["weatherLookup"] = {"status": "future-start"}
        return
    # The archive is delayed. Recent runs use Open-Meteo's past forecast hours,
    # with that distinction retained in provenance rather than called observed.
    recent = start.date() >= (now - timedelta(days=5)).date()
    url = RECENT_URL if recent else ARCHIVE_URL
    hour = int(start.replace(minute=0, second=0, microsecond=0).timestamp())
    params = {"latitude": inputs["latitude"], "longitude": inputs["longitude"],
              "start_date": start.date().isoformat(), "end_date": start.date().isoformat(),
              "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
              "timezone": "UTC", "timeformat": "unixtime", "wind_speed_unit": "kmh"}
    try:
        response = client._request("GET", url, params=params)
        response.raise_for_status()
        hourly = response.json().get("hourly") or {}
        times = hourly.get("time") or []
        slot = next((i for i, value in enumerate(times) if not isinstance(value, bool) and value == hour), None)

        def value(key):
            values = hourly.get(key) or []
            item = values[slot] if slot is not None and slot < len(values) else None
            return float(item) if type(item) in (int, float) and math.isfinite(item) else None

        temp = value("temperature_2m")
        if slot is None or temp is None:
            raise ValueError("No matching hourly temperature")
        humidity = value("relative_humidity_2m")
        humidity = humidity if humidity is not None and 0 <= humidity <= 100 else None
        wind, precip = value("wind_speed_10m"), value("precipitation")
        wind = wind if wind is not None and wind >= 0 else None
        precip = precip if precip is not None and precip >= 0 else None
    except SyncStopped:
        raise
    except Exception:
        activity["weatherLookup"] = {"status": "unavailable"}
        raise GarminPersonalApiError("Run-time weather lookup was unavailable.") from None

    # Preserve the previous enrichment once before correcting it. Failed or
    # incomplete provider responses above never erase old cached measurements.
    if activity.get("tempC") is not None and not weather_is_current(activity):
        activity["previousWeather"] = {key: activity.get(key) for key in WEATHER_FIELDS}
        activity["previousWeather"]["weather"] = activity.get("weather")
    apply_weather(activity, temp, humidity, wind, precip)
    activity["weather"] = {**inputs, "version": WEATHER_VERSION, "status": "available",
                           "provider": "Open-Meteo", "product": "recent-model" if recent else "historical-model",
                           "sampledAtUtc": datetime.fromtimestamp(hour, timezone.utc).isoformat().replace("+00:00", "Z"),
                           "resolution": "start-hour", "fetchedAtUtc": now.isoformat().replace("+00:00", "Z")}
    activity["weatherLookup"] = {"status": "available"}
