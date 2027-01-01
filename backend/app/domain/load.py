"""PMC, ACWR, weekly volume, and training phase.

CTL is a 42-day exponential load. ATL is a 7-day exponential load.
TSB is CTL minus ATL. ACWR is ATL divided by CTL.
Phase cutoffs are the ones from the previous dashboard.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta

from app.domain.athlete import TRAINING
from app.domain.format import METERS_PER_MILE

CTL_DAYS = 42
ATL_DAYS = 7


def tsb_zone(tsb: float | None) -> str:
    if tsb is None:
        return "neutral"
    if tsb < TRAINING["tsbOverreached"]:
        return "overreached"
    if tsb < TRAINING["tsbFatigued"]:
        return "build"
    if tsb <= TRAINING["tsbPeak"]:
        return "peak"
    return "detraining"


def acwr_zone(acwr: float | None) -> str:
    if acwr is None:
        return "unknown"
    if acwr < TRAINING["acwrLow"]:
        return "under"
    if acwr <= TRAINING["acwrOptimalHigh"]:
        return "optimal"
    if acwr <= TRAINING["acwrDanger"]:
        return "elevated"
    return "danger"


def tsb_label(zone: str) -> str:
    return {
        "overreached": "Overreached",
        "build": "Building",
        "peak": "Peak band",
        "detraining": "Fresh",
        "neutral": "No load yet",
    }.get(zone, zone)


def acwr_label(zone: str) -> str:
    return {
        "under": "Under the band",
        "optimal": "Inside the band",
        "elevated": "Above the band",
        "danger": "Injury-risk zone",
        "unknown": "No ratio yet",
    }.get(zone, zone)


def compute_pmc(
    daily_loads: list[tuple[str, float]],
    seed_ctl: float | None = None,
    seed_atl: float | None = None,
) -> list[dict]:
    """daily_loads must be sorted by date and include rest days as zero."""
    if not daily_loads:
        return []
    k_ctl = 1 - math.exp(-1 / CTL_DAYS)
    k_atl = 1 - math.exp(-1 / ATL_DAYS)
    first = daily_loads[0][1]
    ctl = first if seed_ctl is None else seed_ctl
    atl = first if seed_atl is None else seed_atl
    rows: list[dict] = []
    for day, load in daily_loads:
        ctl = ctl + (load - ctl) * k_ctl
        atl = atl + (load - atl) * k_atl
        tsb = ctl - atl
        acwr = (atl / ctl) if ctl > 0 else None
        zone = tsb_zone(tsb)
        ratio_zone = acwr_zone(acwr)
        rows.append(
            {
                "date": day,
                "load": round(load, 1),
                "ctl": round(ctl, 2),
                "atl": round(atl, 2),
                "tsb": round(tsb, 2),
                "acwr": round(acwr, 3) if acwr is not None else None,
                "tsbZone": zone,
                "acwrZone": ratio_zone,
                "tsbLabel": tsb_label(zone),
                "acwrLabel": acwr_label(ratio_zone),
                "source": "modeled",
            }
        )
    return rows


def index_by_date(rows: list[dict]) -> dict[str, dict]:
    return {row["date"]: row for row in rows}


def daily_loads_from_activities(
    activities: list[dict],
    start: date,
    end: date,
    prior: list[dict] | None = None,
) -> list[tuple[str, float]]:
    totals: dict[str, float] = defaultdict(float)
    for item in prior or []:
        totals[item["date"]] += float(item.get("load") or 0)
    for activity in activities:
        totals[activity["date"]] += float(activity.get("trainingLoad") or 0)
    cursor = start
    series: list[tuple[str, float]] = []
    while cursor <= end:
        key = cursor.isoformat()
        series.append((key, totals.get(key, 0.0)))
        cursor += timedelta(days=1)
    return series


def training_phase(series: list[dict]) -> dict:
    """Port of get_current_training_phase, using the modeled series."""
    if len(series) < 14:
        return {
            "name": "Unknown",
            "ctlTrend": 0,
            "ctlDelta28": None,
            "description": "Not enough load history to name a phase.",
        }
    window = series[-28:] if len(series) >= 28 else series
    ctl_values = [row["ctl"] for row in window if row.get("ctl") is not None]
    if len(ctl_values) < 14:
        return {
            "name": "Unknown",
            "ctlTrend": 0,
            "ctlDelta28": None,
            "description": "Not enough CTL history to name a phase.",
        }
    current = ctl_values[-1]
    previous = ctl_values[0]
    trend = (current - previous) / max(len(ctl_values), 1)
    delta = current - previous
    tsb = window[-1]["tsb"]
    if trend > 1.5:
        name = "Build"
        description = f"CTL is rising {trend:.1f} per day. This is a steep build, and the fatigue is part of it."
    elif trend > 0.3:
        name = "Development"
        description = "CTL is climbing steadily. The load is progressive rather than flat."
    elif trend > -0.5:
        if tsb > 0:
            name = "Peak"
            description = "CTL is holding and TSB is positive. Fitness is available."
        else:
            name = "Maintenance"
            description = "CTL is steady. This is holding fitness, not adding a big new block."
    elif trend > -2:
        name = "Taper"
        description = f"CTL is coming down. TSB is {tsb:+.0f}, so form is rising as load leaves."
    else:
        name = "Recovery"
        description = "Load has dropped hard. This reads as recovery or time off."
    return {
        "name": name,
        "ctlTrend": round(trend, 2),
        "ctlDelta28": round(delta, 1),
        "description": description,
    }


def weekly_volume(activities: list[dict], weeks: int = 20, end: date | None = None) -> list[dict]:
    if end is None:
        end = date.today()
    start = end - timedelta(days=weeks * 7)
    buckets: dict[str, dict] = {}
    for activity in activities:
        day = date.fromisoformat(activity["date"])
        if day < start or day > end:
            continue
        week_start = day - timedelta(days=day.weekday())
        key = week_start.isoformat()
        bucket = buckets.setdefault(
            key,
            {"week": key, "runMeters": 0.0, "rideMeters": 0.0, "load": 0.0, "sessions": 0},
        )
        sport = activity.get("sport")
        distance = float(activity.get("distanceMeters") or 0)
        if sport == "running":
            bucket["runMeters"] += distance
        elif sport == "cycling":
            bucket["rideMeters"] += distance
        bucket["load"] += float(activity.get("trainingLoad") or 0)
        bucket["sessions"] += 1
    rows = []
    for key in sorted(buckets):
        bucket = buckets[key]
        rows.append(
            {
                "week": key,
                "runKm": round(bucket["runMeters"] / 1000, 2),
                "rideKm": round(bucket["rideMeters"] / 1000, 2),
                "runMiles": round(bucket["runMeters"] / METERS_PER_MILE, 2),
                "rideMiles": round(bucket["rideMeters"] / METERS_PER_MILE, 2),
                "load": round(bucket["load"], 1),
                "sessions": bucket["sessions"],
            }
        )
    return rows
