"""Outlier rules ported from the previous dashboard.

Detectors return flags. They do not write a database and they do not call a model.
"""

from __future__ import annotations

from datetime import date

from app.domain.athlete import OUTLIER
from app.domain.readiness import day_read, describe


def detect_outliers(
    activities: list[dict],
    wellness: list[dict],
    sleep: list[dict],
    vo2: list[dict],
    load_points: list[dict],
) -> list[dict]:
    flags: list[dict] = []
    flags.extend(_pace_hr(activities))
    flags.extend(_resting_hr(wellness))
    flags.extend(_recovery(sleep, wellness))
    flags.extend(_vo2(vo2))
    flags.extend(_acwr(load_points))
    flags.sort(key=lambda item: item["date"], reverse=True)
    return flags


def _flag(date: str, metric: str, title: str, detail: str, value: float, z: float, activity_id: str | None = None) -> dict:
    return {
        "id": f"{metric}-{date}" + (f"-{activity_id}" if activity_id else ""),
        "date": date,
        "metric": metric,
        "title": title,
        "detail": detail,
        "value": round(float(value), 3),
        "z": round(float(z), 2),
        "activityId": activity_id,
    }


def _pace_hr(activities: list[dict]) -> list[dict]:
    """Flag runs whose heart rate sits well above the recent pace-to-HR line.

    The previous dashboard divided heart rate by pace. That ratio gets larger
    on fast workouts, so it flagged the hard sessions instead of a run that
    was expensive for its pace. This uses the residual against a straight
    line fit on the same runs, which matches the original note: harder than
    normal for the pace. The z-score cutoff is unchanged.
    """
    rows = []
    for activity in activities:
        if activity.get("sport") != "running":
            continue
        distance = activity.get("distanceMeters") or 0
        pace = activity.get("pacePerKmSeconds")
        hr = activity.get("avgHr")
        if distance < OUTLIER["minRunDistanceKm"] * 1000:
            continue
        if not pace or not hr or not (180 <= pace <= 600):
            continue
        rows.append(activity)
    rows = rows[-120:]
    if len(rows) < 20:
        return []
    n = len(rows)
    sum_x = sum(row["pacePerKmSeconds"] for row in rows)
    sum_y = sum(row["avgHr"] for row in rows)
    sum_xx = sum(row["pacePerKmSeconds"] ** 2 for row in rows)
    sum_xy = sum(row["pacePerKmSeconds"] * row["avgHr"] for row in rows)
    denom = n * sum_xx - sum_x**2
    if denom == 0:
        return []
    slope = (n * sum_xy - sum_x * sum_y) / denom
    intercept = (sum_y - slope * sum_x) / n
    residuals = [row["avgHr"] - (intercept + slope * row["pacePerKmSeconds"]) for row in rows]
    mean = sum(residuals) / n
    variance = sum((item - mean) ** 2 for item in residuals) / n
    std = variance**0.5
    if std == 0:
        return []
    flags = []
    for activity, residual in zip(rows, residuals):
        z = (residual - mean) / std
        if z > OUTLIER["zScoreThreshold"]:
            flags.append(
                _flag(
                    activity["date"],
                    "hr_pace_ratio",
                    "Heart rate was high for the pace",
                    (
                        f"{activity['name']}: {int(activity['avgHr'])} bpm, "
                        f"{residual:.0f} bpm above the pace line, z {z:.1f}."
                    ),
                    residual,
                    z,
                    activity.get("id"),
                )
            )
    return flags


def _resting_hr(wellness: list[dict]) -> list[dict]:
    rows = [row for row in wellness if row.get("restingHeartRate")]
    rows = sorted(rows, key=lambda row: row["date"])[-60:]
    if len(rows) < 10:
        return []
    values = [row["restingHeartRate"] for row in rows]
    mean = sum(values) / len(values)
    variance = sum((item - mean) ** 2 for item in values) / len(values)
    std = variance ** 0.5 or 1
    flags = []
    for index, row in enumerate(rows):
        window = values[max(0, index - 13) : index + 1]
        if len(window) < 5:
            continue
        rolling = sum(window) / len(window)
        spike = row["restingHeartRate"] - rolling
        if spike > OUTLIER["restingHrSpikeBpm"]:
            flags.append(
                _flag(
                    row["date"],
                    "resting_hr_spike",
                    "Resting heart rate is up",
                    f"{int(row['restingHeartRate'])} bpm, {spike:.0f} above the 14-day mean of {rolling:.0f}.",
                    row["restingHeartRate"],
                    spike / std,
                )
            )
    return flags[-10:]


def _recovery(sleep: list[dict], wellness: list[dict]) -> list[dict]:
    """Flag two or more low-recovery days within a week.

    Garmin sends no recovery score on this connection, so a day reads low when
    at least two of Body Battery peak, sleep score and HRV against its weekly
    average are down together (see app/domain/readiness.py). One flag for the
    stretch, not a sentence for every day; it waits for two days, not one.
    """
    sleep_by = {row["date"]: row for row in sleep if row.get("date")}
    wellness_by = {row["date"]: row for row in wellness if row.get("date")}
    days = sorted(set(sleep_by) | set(wellness_by))[-30:]
    reads = [(day, read) for day in days if (read := day_read(sleep_by.get(day), wellness_by.get(day)))]
    if len(reads) < 5:
        return []
    low = [(day, read) for day, read in reads if read["level"] == "low"]
    if len(low) < 2:
        return []
    last = date.fromisoformat(low[-1][0])
    stretch = [(day, read) for day, read in low if (last - date.fromisoformat(day)).days < 7]
    if len(stretch) < 2:
        return []
    nights = ", ".join(day for day, _ in stretch)
    return [
        _flag(
            stretch[-1][0],
            "recovery_low",
            "Recovery has read low",
            (
                f"Recovery read low on {nights}. {describe(stretch[-1][1])} "
                "Low means at least two of Body Battery, sleep score and HRV were down together. The rule waits for two days, not one."
            ),
            len(stretch),
            0,
        )
    ]


def _vo2(vo2: list[dict]) -> list[dict]:
    rows = sorted([row for row in vo2 if row.get("value") is not None], key=lambda row: row["date"])[-30:]
    if len(rows) < 10:
        return []
    values = [row["value"] for row in rows]
    mean = sum(values) / len(values)
    variance = sum((item - mean) ** 2 for item in values) / len(values)
    std = variance ** 0.5 or 0.5
    flags = []
    for index, row in enumerate(rows):
        if index < 7:
            continue
        drop = row["value"] - rows[index - 7]["value"]
        if drop < -OUTLIER["vo2maxDropPoints"]:
            flags.append(
                _flag(
                    row["date"],
                    "vo2max_drop",
                    "VO2max dropped",
                    f"VO2max {row['value']:.1f}, down {abs(drop):.1f} from seven samples earlier.",
                    row["value"],
                    abs(drop) / std,
                )
            )
    return flags[-5:]


def _acwr(load_points: list[dict]) -> list[dict]:
    # The old screen only looked at 14 days, so a spike disappeared the next week.
    # Keep the same 1.50 line and surface it for the open block.
    rows = [row for row in load_points if row.get("acwr") is not None][-120:]
    flags = []
    for row in rows:
        if row["acwr"] > OUTLIER["acwrDanger"]:
            z = (row["acwr"] - 1.3) / 0.2
            flags.append(
                _flag(
                    row["date"],
                    "high_acwr",
                    "Acute load is ahead of the base",
                    f"ACWR {row['acwr']:.2f}. The danger line is {OUTLIER['acwrDanger']:.2f}.",
                    row["acwr"],
                    z,
                )
            )
    return flags
