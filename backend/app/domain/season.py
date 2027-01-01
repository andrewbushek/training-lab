"""The road to race day: one row per week from now to the primary race.

Coach (Claude) writes the season. This module decides which weeks it must
cover, checks the shape of what comes back, and applies step-up limits so a
single generous week can never be saved as written. Nothing here calls a model.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1
MAX_WEEKS = 30
# Step-up limits. A week may exceed the biggest week so far by 10% or 3 miles,
# whichever is larger; the long run may grow 2 miles past the longest so far.
WEEK_STEP_RATIO = 1.10
WEEK_STEP_MILES = 3.0
LONG_RUN_STEP_MILES = 2.0
LONG_RUN_CAP_MILES = 22.0
WEEK_CAP_MILES = 80.0
# Share of the season's biggest week allowed in the two weeks before race week.
TAPER_SHARES = (0.75, 0.9)
RACE_WEEK_CAP_MILES = 30.0
# After time off the recent peak can be near zero; a week may always reach this much.
WEEK_FLOOR_MILES = 15.0

Phase = Literal["base", "build", "peak", "taper", "race"]


class SeasonWeek(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    weekStart: date
    phase: Phase
    miles: float = Field(ge=0, le=140)
    longRunMiles: float = Field(ge=0, le=30)
    downWeek: bool = False
    workout: str = Field(default="", max_length=220)
    focus: str = Field(default="", max_length=260)


class SeasonDraft(BaseModel):
    """What Coach returns. Every field is checked before anything is saved."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    summary: str = Field(min_length=1, max_length=1200)
    goalRead: str = Field(min_length=1, max_length=800)
    weeks: list[SeasonWeek] = Field(min_length=1, max_length=MAX_WEEKS)


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def season_mondays(as_of: date, race_day: date) -> list[date]:
    """Every Monday from the current week through race week, capped at MAX_WEEKS."""
    first, last = monday_of(as_of), monday_of(race_day)
    if last < first:
        return []
    mondays = [first + timedelta(weeks=index) for index in range((last - first).days // 7 + 1)]
    # A far-off race gets the final MAX_WEEKS planned; earlier weeks stay automatic.
    return mondays[-MAX_WEEKS:]


def weekly_history(activities: list[dict], as_of: date, weeks: int = 16) -> list[dict]:
    """Run miles, longest run and run count for each recent week, oldest first.

    The current week is included and marked partial.
    """
    current = monday_of(as_of)
    start = current - timedelta(weeks=weeks - 1)
    rows = {(start + timedelta(weeks=index)).isoformat(): {"miles": 0.0, "longest": 0.0, "runs": 0} for index in range(weeks)}
    for activity in activities:
        if activity.get("sport") != "running":
            continue
        try:
            day = date.fromisoformat(str(activity.get("date") or "")[:10])
        except ValueError:
            continue
        key = monday_of(day).isoformat()
        distance = activity.get("distanceMeters")
        if key not in rows or day > as_of or type(distance) not in (int, float):
            continue
        run_miles = max(0.0, float(distance)) / 1609.344
        rows[key]["miles"] += run_miles
        rows[key]["longest"] = max(rows[key]["longest"], run_miles)
        rows[key]["runs"] += 1
    return [
        {"weekStart": key, "miles": round(row["miles"], 1), "longestRunMiles": round(row["longest"], 1),
         "runs": row["runs"], "partial": key == current.isoformat()}
        for key, row in sorted(rows.items())
    ]


def basis_from_history(history: list[dict]) -> dict:
    """Where the step-up limits start: the last three finished weeks."""
    complete = [row for row in history if not row.get("partial")]
    recent = complete[-3:]
    partial = next((row for row in history if row.get("partial")), None)
    return {
        "currentWeekMiles": partial["miles"] if partial else 0.0,
        "recentPeakMiles": max((row["miles"] for row in recent), default=0.0),
        "recentAverageMiles": round(sum(row["miles"] for row in recent) / len(recent), 1) if recent else 0.0,
        "recentLongestRunMiles": max([row["longestRunMiles"] for row in recent] + [partial["longestRunMiles"] if partial else 0.0], default=0.0),
        "weeksOfHistory": sum(1 for row in complete if row["runs"]),
    }


def limits_for_model(basis: dict) -> dict:
    """The same limits, stated for Coach so it plans inside them."""
    return {
        "weekStepRatio": WEEK_STEP_RATIO, "weekStepMiles": WEEK_STEP_MILES,
        "longRunStepMiles": LONG_RUN_STEP_MILES, "longRunCapMiles": LONG_RUN_CAP_MILES,
        "weekCapMiles": WEEK_CAP_MILES, "raceWeekCapMiles": RACE_WEEK_CAP_MILES,
        "taperSharesOfPeak": {"twoWeeksOut": TAPER_SHARES[1], "oneWeekOut": TAPER_SHARES[0]},
        "startFromPeakMiles": basis["recentPeakMiles"], "startFromLongestRunMiles": basis["recentLongestRunMiles"],
    }


def _label(week_start: date) -> str:
    return f"{week_start.day} {week_start.strftime('%b')}"


def apply_limits(draft: SeasonDraft, mondays: list[date], basis: dict) -> tuple[list[dict], list[str]]:
    """Return the weeks as they may be saved, plus a plain note for each trim.

    Raises ValueError when the draft does not cover exactly the expected weeks.
    """
    if [week.weekStart for week in draft.weeks] != mondays:
        raise ValueError("Season weeks do not match the calendar to race day.")
    weeks = [week.model_dump(mode="json") for week in draft.weeks]
    notes: list[str] = []
    logged = max(float(basis.get("currentWeekMiles") or 0), 0.0)
    # Miles already run this week count: the limits start from whichever is bigger.
    biggest = max(float(basis.get("recentPeakMiles") or 0), logged, 0.0)
    start_peak = biggest
    longest = max(float(basis.get("recentLongestRunMiles") or 0), 0.0)
    last = len(weeks) - 1
    for index, week in enumerate(weeks):
        label = _label(mondays[index])
        race_week = index == last
        week["phase"] = "race" if race_week else ("taper" if week["phase"] == "race" else week["phase"])
        allowed = min(WEEK_CAP_MILES, max(biggest * WEEK_STEP_RATIO, biggest + WEEK_STEP_MILES, WEEK_FLOOR_MILES))
        if race_week:
            allowed = min(allowed, RACE_WEEK_CAP_MILES)
        if week["miles"] > allowed + 0.05:
            notes.append(f"Week of {label}: {week['miles']:g} mi trimmed to {math.floor(allowed)} mi (step-up limit).")
            week["miles"] = float(math.floor(allowed))
        if index == 0 and not race_week and week["miles"] < logged:
            # The week in progress cannot be planned below what is already on the log.
            week["miles"] = float(math.ceil(logged))
        if race_week:
            # Race week miles are the running before race day; the race is not a long run.
            week["longRunMiles"] = min(week["longRunMiles"], week["miles"])
        else:
            long_allowed = min(LONG_RUN_CAP_MILES, longest + LONG_RUN_STEP_MILES)
            if week["longRunMiles"] > long_allowed + 0.05:
                notes.append(f"Week of {label}: long run {week['longRunMiles']:g} mi trimmed to {math.floor(long_allowed)} mi.")
                week["longRunMiles"] = float(math.floor(long_allowed))
            if week["longRunMiles"] > week["miles"]:
                week["longRunMiles"] = week["miles"]
            longest = max(longest, week["longRunMiles"])
            biggest = max(biggest, week["miles"])
    # The last two weeks before race week must come down from the biggest week.
    # A short season tapers from the recent peak, since it has no big week of its own.
    # The peak is measured before the taper window, so a taper week cannot set its own ceiling.
    peak = max([week["miles"] for week in weeks[:max(0, last - len(TAPER_SHARES))]] + [start_peak])
    for back, share in enumerate(TAPER_SHARES, start=1):
        index = last - back
        if index < 0:
            continue
        ceiling = max(peak * share, logged if index == 0 else 0.0)
        if weeks[index]["miles"] > ceiling + 0.05:
            notes.append(f"Week of {_label(mondays[index])}: {weeks[index]['miles']:g} mi trimmed to {math.floor(ceiling)} mi for the taper.")
            weeks[index]["miles"] = float(math.floor(ceiling))
            weeks[index]["longRunMiles"] = min(weeks[index]["longRunMiles"], weeks[index]["miles"])
        if weeks[index]["phase"] not in {"taper", "peak"}:
            weeks[index]["phase"] = "taper"
    return weeks, notes


def build_record(*, draft: SeasonDraft, mondays: list[date], basis: dict, race: dict, as_of: date, created_at: str, course: dict | None = None) -> dict:
    weeks, notes = apply_limits(draft, mondays, basis)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "createdAt": created_at,
        "asOf": as_of.isoformat(),
        "raceId": race.get("id"),
        "raceDate": race["date"],
        "raceDistanceKm": race.get("distanceKm"),
        "goalSeconds": race.get("goalSeconds"),
        # What Coach knew about the ground, to notice when a course arrives later.
        "course": course,
        "basis": basis,
        "summary": draft.summary.strip(),
        "goalRead": draft.goalRead.strip(),
        "weeks": weeks,
        "limitNotes": notes,
    }


def is_current(record: dict | None, race: dict | None) -> bool:
    """A saved season only counts while it still points at the same race and goal."""
    if not record or not race or record.get("schemaVersion") != SCHEMA_VERSION:
        return False
    return (record.get("raceDate") == race.get("date") and record.get("raceId") == race.get("id")
            and record.get("goalSeconds") == race.get("goalSeconds") and record.get("raceDistanceKm") == race.get("distanceKm"))


def week_for(record: dict | None, monday: date) -> dict | None:
    for week in (record or {}).get("weeks") or []:
        if week.get("weekStart") == monday.isoformat():
            return week
    return None
