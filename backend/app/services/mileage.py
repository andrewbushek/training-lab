"""Run-only cached mileage, using the profile timezone when instants exist."""
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import math


def running_mileage(activities, end, timezone_name):
    try:
        zone = ZoneInfo(timezone_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        zone = ZoneInfo("UTC")
    end = date.fromisoformat(end)
    starts = {"last7": end - timedelta(days=6), "week": end - timedelta(days=end.weekday())}
    totals = {key: {"miles": 0.0, "runs": 0, "missingDistance": 0, "start": start.isoformat()} for key,start in starts.items()}
    seen = set()
    fallback = 0
    for activity in activities:
        identity = str(activity.get("id") or "")
        if activity.get("sport") != "running" or not identity or identity in seen:
            continue
        seen.add(identity)
        instant = activity.get("startedAtUtc")
        try:
            parsed = datetime.fromisoformat(instant.replace("Z", "+00:00"))
            if parsed.tzinfo is None: raise ValueError()
            day = parsed.astimezone(zone).date()
        except (ValueError, TypeError, AttributeError):
            try: day = date.fromisoformat(str(activity.get("date", ""))[:10])
            except ValueError: continue
            if starts["last7"] <= day <= end: fallback += 1
        distance = activity.get("distanceMeters")
        valid = type(distance) in (int, float) and math.isfinite(distance) and distance >= 0
        for key,start in starts.items():
            if start <= day <= end:
                totals[key]["runs"] += 1
                if valid: totals[key]["miles"] += distance / 1609.344
                else: totals[key]["missingDistance"] += 1
    return {**totals, "end": end.isoformat(), "timezone": str(zone), "dateFallbackRuns": fallback}
