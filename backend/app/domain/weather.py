"""Weather-adjusted pace.

Same rule as the previous dashboard: above 15 C, pace slows about 0.6% per
degree. Dew point above 16 C adds 0.3% per degree. Adjusted pace is the
effort with that penalty removed, an estimate of the pace in milder air.
"""

from __future__ import annotations

import math

from app.domain.athlete import TRAINING


def dew_point_c(temp_c: float | None, humidity_pct: float | None) -> float | None:
    if temp_c is None or humidity_pct is None:
        return None
    try:
        humidity = float(humidity_pct)
        temp = float(temp_c)
    except (TypeError, ValueError):
        return None
    if humidity <= 0 or humidity > 100:
        return None
    a = 17.625
    b = 243.04
    gamma = math.log(humidity / 100.0) + (a * temp) / (b + temp)
    return round((b * gamma) / (a - gamma), 1)


def weather_factor(temp_c: float | None, dew_c: float | None) -> float:
    factor = 1.0
    if temp_c is not None and temp_c > TRAINING["tempThresholdC"]:
        factor *= 1 + TRAINING["tempPenaltyPerDegree"] * (temp_c - TRAINING["tempThresholdC"])
    if dew_c is not None and dew_c > TRAINING["dewPointHumidThreshold"]:
        factor *= 1 + 0.003 * (dew_c - TRAINING["dewPointHumidThreshold"])
    return factor


def adjust_pace(pace_s_per_km: float | None, temp_c: float | None, dew_c: float | None) -> float | None:
    if not pace_s_per_km or pace_s_per_km <= 0 or (temp_c is None and dew_c is None):
        return None
    factor = weather_factor(temp_c, dew_c)
    if factor <= 1:
        return round(float(pace_s_per_km), 1)
    return round(float(pace_s_per_km) / factor, 1)


def conditions_label(temp_c: float | None, dew_c: float | None, precip_mm: float | None = None) -> str:
    if precip_mm and precip_mm > 0.5:
        return "Rain"
    if temp_c is not None and temp_c > 27:
        return "Hot"
    if dew_c is not None and dew_c > TRAINING["dewPointHumidThreshold"]:
        return "Humid"
    if temp_c is not None and temp_c < 5:
        return "Cold"
    return "Unknown" if temp_c is None and dew_c is None else "Mild"


def weather_sentence(pace: float | None, adjusted: float | None, temp_c: float | None, dew_c: float | None, weather: dict | None = None, lookup: dict | None = None) -> str:
    """What it was like when the session started, and for a run, what that cost. `pace` is only given for runs."""
    if temp_c is None:
        return {
            "missing-location": "No weather here, because Garmin didn’t say where this started.",
            "missing-time": "No weather here, because Garmin didn’t say exactly when this started.",
            "future-start": "No weather here, because Garmin’s start time is still ahead.",
        }.get((lookup or {}).get("status"), "No weather for this session yet.")
    from app.domain.format import fmt_pace_mi

    air = "" if dew_c is None else " and humid" if dew_c > TRAINING["dewPointHumidThreshold"] else " and dry" if dew_c < 10 else ""
    sentence = f"{temp_c:.0f}°C{air} when you started."
    seconds = round((pace - adjusted) * 1.609344) if pace is not None and adjusted is not None and weather_factor(temp_c, dew_c) > 1.005 else 0
    if seconds > 0:
        sentence += f" That cost you about {seconds} seconds a mile: your {fmt_pace_mi(pace)} is worth about {fmt_pace_mi(adjusted)} in cool air."
    elif pace is not None:
        sentence += " Not enough to slow you down."
    return sentence + (" It’s Open-Meteo’s estimate for that hour." if (weather or {}).get("sampledAtUtc") else "")
