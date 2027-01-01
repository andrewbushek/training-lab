"""Neutral onboarding defaults and user-configured race targets."""

from __future__ import annotations

# Live onboarding starts empty. Private values belong in the authenticated profile store.
ATHLETE: dict = {
    "name": "", "currentAge": None, "goalMarathonSeconds": None,
    "bqTargets": {}, "bqCutoffBufferSeconds": None, "triathlonGoal": "",
    "prMarathonSeconds": None, "prHalfSeconds": None, "prDate": "",
    "prRaceName": "", "prBuildStart": "", "prBuildEnd": "", "timezone": "UTC",
    "races": [], "primaryRaceId": None, "forecastLocation": None,
    "forecastLocationMode": "disabled", "forecastWindow": "morning", "forecastEarliestStart": None,
    # The VO2 max shown on the athlete's own watch, typed in to compare with the app's estimate.
    "watchVo2max": None,
}

TRAINING: dict = {
    "tsbOverreached": -30,
    "tsbFatigued": -10,
    "tsbPeak": 5,
    "acwrLow": 0.8,
    "acwrOptimalLow": 0.8,
    "acwrOptimalHigh": 1.3,
    "acwrDanger": 1.5,
    "tempThresholdC": 15.0,
    "tempPenaltyPerDegree": 0.006,
    "dewPointHumidThreshold": 16.0,
}

OUTLIER: dict = {
    "zScoreThreshold": 2.5,
    "restingHrSpikeBpm": 8,
    "sleepRecoveryFloor": 40,
    "vo2maxDropPoints": 2.0,
    "acwrDanger": 1.5,
    "minRunDistanceKm": 5.0,
}

SYNC: dict = {
    "minHoursBetweenSync": 6,
    "activityLookbackDays": 30,
    "initialLookbackDays": 120,
}

EDITABLE_FIELDS = (
    "name",
    "currentAge",
    "goalMarathonSeconds",
    "bqTargets",
    "bqCutoffBufferSeconds",
    "triathlonGoal",
    "prMarathonSeconds",
    "prHalfSeconds",
    "prDate",
    "prRaceName",
    "prBuildStart",
    "prBuildEnd",
    "timezone",
    "races",
    "primaryRaceId",
    "forecastLocation",
    "forecastLocationMode",
    "forecastWindow",
    "forecastEarliestStart",
    "watchVo2max",
)


def default_athlete() -> dict:
    from copy import deepcopy
    return deepcopy(ATHLETE)


def merge_athlete(overrides: dict | None) -> dict:
    athlete = default_athlete()
    if not overrides:
        return athlete
    for key in EDITABLE_FIELDS:
        if key not in overrides:
            continue
        if key == "bqTargets" and isinstance(overrides[key], dict):
            merged = dict(athlete["bqTargets"])
            for band, value in overrides[key].items():
                if value is not None:
                    merged[band] = int(value)
            athlete["bqTargets"] = merged
        else:
            athlete[key] = overrides[key]
    return athlete


def bq_age_group(athlete: dict, race_day_age: int | None = None) -> str:
    age = race_day_age if race_day_age is not None else athlete.get("currentAge")
    if age is None:
        return ""
    if age <= 34:
        return "18-34"
    if age <= 39:
        return "35-39"
    if age <= 44:
        return "40-44"
    return "45-49"


def bq_target_seconds(athlete: dict, race_day_age: int | None = None) -> int | None:
    value = (athlete.get("bqTargets") or {}).get(bq_age_group(athlete, race_day_age))
    return int(value) if value else None


def bq_cutoff_seconds(athlete: dict, race_day_age: int | None = None) -> int | None:
    target = bq_target_seconds(athlete, race_day_age)
    buffer = athlete.get("bqCutoffBufferSeconds")
    return target - int(buffer) if target is not None and buffer is not None else None
