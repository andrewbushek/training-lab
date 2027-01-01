"""Time and pace formatting shared by plan copy and tests."""

from __future__ import annotations

METERS_PER_MILE = 1609.344
KM_PER_MILE = 1.609344


def fmt_hms(seconds: float | int | None) -> str:
    if seconds is None or seconds <= 0:
        return "--:--:--"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def fmt_clock(seconds: float | int | None) -> str:
    """Always H:MM:SS, including a zero hour, for race times."""
    if seconds is None or seconds <= 0:
        return "--:--:--"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def sec_per_mile(sec_per_km: float | None) -> float | None:
    if not sec_per_km or sec_per_km <= 0:
        return None
    return sec_per_km * KM_PER_MILE


def fmt_pace_mi(sec_per_km: float | None) -> str:
    pace = sec_per_mile(sec_per_km)
    if pace is None:
        return "--"
    minutes, secs = divmod(int(round(pace)), 60)
    return f"{minutes}:{secs:02d}"


def fmt_pace_km(sec_per_km: float | None) -> str:
    if not sec_per_km or sec_per_km <= 0:
        return "--"
    minutes, secs = divmod(int(round(sec_per_km)), 60)
    return f"{minutes}:{secs:02d}"


def miles(meters: float | None) -> float:
    return (meters or 0) / METERS_PER_MILE


def fmt_miles(meters: float | None, digits: int = 1) -> str:
    return f"{miles(meters):.{digits}f}"


def parse_hms(value: str) -> int:
    parts = [int(part) for part in value.strip().split(":")]
    if len(parts) == 3:
        hours, minutes, secs = parts
    elif len(parts) == 2:
        hours = 0
        minutes, secs = parts
    else:
        raise ValueError("Use H:MM:SS")
    if min(hours, minutes, secs) < 0 or minutes > 59 or secs > 59:
        raise ValueError("Use H:MM:SS")
    return hours * 3600 + minutes * 60 + secs
