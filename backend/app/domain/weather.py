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
    status = (lookup or {}).get("status")
    if temp_c is None:
        messages = {
            "missing-location": "Run-time weather unavailable: Garmin did not provide valid activity GPS. No location was assumed.",
            "missing-time": "Run-time weather unavailable: Garmin did not provide an unambiguous start time. No time or timezone was assumed.",
            "future-start": "Run-time weather unavailable: the Garmin start is in the future.",
            "legacy": "Run-time weather is awaiting a refresh. The earlier fixed-time estimate is not used for pace adjustment.",
        }
        return messages.get(status, "Run-time weather unavailable. No heat-adjusted pace is estimated.")
    provenance = ""
    if weather and weather.get("sampledAtUtc"):
        provenance = f"Open-Meteo hourly estimate at the activity GPS for {weather['sampledAtUtc']} (UTC hour containing the start). "

    if pace is None:
        return provenance + f"{temp_c:.0f} C. No pace to adjust."
    temp_bit = f"{temp_c:.0f} C" if temp_c is not None else "unknown temperature"
    dew_bit = f"dew point {dew_c:.0f} C" if dew_c is not None else "no dew point"
    factor = weather_factor(temp_c, dew_c)
    if factor <= 1.005 or adjusted is None:
        qualifier = "No heat penalty from the available conditions." if dew_c is None else "Under the heat and humidity thresholds."
        return provenance + f"{temp_bit}, {dew_bit}. {qualifier} Adjusted pace matches the watch."
    from app.domain.format import fmt_pace_mi

    gap = sec_gap_mi(pace, adjusted)
    return (
        provenance + f"{temp_bit}, {dew_bit}. Heat or humidity penalty is on. "
        f"Watch pace {fmt_pace_mi(pace)} /mi, adjusted {fmt_pace_mi(adjusted)} /mi ({gap})."
    )


def sec_gap_mi(raw: float, adjusted: float) -> str:
    delta = round((raw - adjusted) * 1.609344)
    if delta == 0:
        return "no change"
    return f"{delta} sec/mi of penalty removed"
