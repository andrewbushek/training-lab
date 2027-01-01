"""The morning brief and the Sunday review.

Both are written by Coach from a scheduled job, with nobody signed in. This
module decides what Coach is sent and checks what comes back. As everywhere
else, only numbers, ISO dates and the planner's own fixed wording leave the
snapshot: no activity names, notes, race names or places.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain import readiness
from app.domain import season as season_plan
from app.domain.plan_preferences import PlanPreferences
from app.services import coach
from app.store.memory import Snapshot

BRIEF_TIMEOUT_SECONDS = 60
REVIEW_TIMEOUT_SECONDS = 100
SEASON_WEEK_KEYS = ("weekStart", "phase", "miles", "longRunMiles", "downWeek", "workout")
WEATHER_KEYS = ("level", "start", "temperatureC", "feelsLikeC", "rainPct", "highFeelsLikeC", "hottestHour", "slowdownPct", "peakSlowdownPct")


class BriefReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=450)
    call: Literal["go", "ease", "rest"]


class ReviewReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grade: Literal["ahead", "on-track", "behind"]
    summary: str = Field(min_length=1, max_length=700)
    next: str = Field(min_length=1, max_length=450)
    preferences: dict | None = None


def _session(session: dict) -> dict:
    row = {"sport": session.get("sport"), "status": session.get("status")}
    miles = round((session.get("distanceMeters") or 0) / 1609.344, 1)
    if miles:
        row["miles"] = miles
    if session.get("effort"):
        row["effort"] = session["effort"]
    if session.get("paceLabel"):
        row["paceLabel"] = session["paceLabel"]
    if session.get("status") == "planned":
        # A planned session's title is the planner's own wording. A finished
        # one may carry the name typed into Garmin, so its title is never sent.
        row["title"] = session.get("title")
        if session.get("heatPaceLabel"):
            row["heatPaceLabel"] = session["heatPaceLabel"]
    return {key: value for key, value in row.items() if value is not None}


def _day(day: dict) -> dict:
    return {"date": day.get("date"), "weekday": day.get("weekday"), "relation": day.get("relation"),
            "sessions": [_session(session) for session in day.get("sessions") or []]}


def _week_totals(plan: dict) -> dict:
    return {key: plan.get(key) for key in ("weekStart", "targetMiles", "loggedMiles", "plannedRunMiles", "unscheduledMiles", "weekFeel") if plan.get(key) is not None}


def _season_week(week: dict | None) -> dict | None:
    return {key: week[key] for key in SEASON_WEEK_KEYS if key in week} if week else None


def _exact(rows: list[dict], day: date) -> dict | None:
    return next((row for row in rows if str(row.get("date"))[:10] == day.isoformat()), None)


def _recovery(snapshot: Snapshot, day: date) -> dict | None:
    read = readiness.day_read(_exact(snapshot.sleep, day), _exact(snapshot.wellness, day))
    return {"level": read["level"], "signals": read["signals"]} if read else None


def _fit(context: dict) -> dict:
    """Stay inside the outbound size limit by dropping the bulkiest optional parts first."""
    for optional in (None, "mealEstimates", "forecastPlanning", "trainingByDayAndSport"):
        if optional:
            context.pop(optional, None)
        if len(json.dumps(context, allow_nan=False, separators=(",", ":")).encode("utf-8")) <= coach.MAX_CONTEXT_BYTES:
            return context
    raise coach.CoachUnavailable()


def last_night_received(snapshot: Snapshot, today: date) -> bool:
    row = _exact(snapshot.sleep, today) or {}
    return bool(row.get("overallScore") or row.get("totalSleepSeconds"))


def brief_context(snapshot: Snapshot, plan: dict) -> dict:
    """Today's session, last night's recovery and the week so far, on top of the usual 14 days."""
    today = date.fromisoformat(snapshot.as_of)
    days = plan.get("days") or []
    tomorrow = next((day for day in days if day.get("date") == (today + timedelta(days=1)).isoformat()), None)
    weather = (plan.get("today") or {}).get("weather") or {}
    context = coach.build_context(snapshot)
    context["brief"] = {
        "today": today.isoformat(),
        "weekday": today.strftime("%A"),
        "todaySessions": [_session(session) for session in (plan.get("today") or {}).get("sessions") or []],
        "tomorrowSessions": [_session(session) for session in tomorrow["sessions"]] if tomorrow else None,
        "todayWeather": {key: weather[key] for key in WEATHER_KEYS if weather.get(key) is not None} or None,
        "lastNightSleepReceived": last_night_received(snapshot, today),
        "recoveryToday": _recovery(snapshot, today),
        "recoveryYesterday": _recovery(snapshot, today - timedelta(days=1)),
        "recoveryWeek": readiness.week_read(snapshot.sleep, snapshot.wellness, today),
        "week": _week_totals(plan),
        "seasonWeek": _season_week(plan.get("seasonWeek")),
    }
    return _fit(context)


def review_context(snapshot: Snapshot, plan: dict, next_plan: dict, next_preferences: dict) -> dict:
    """The week just run against its plan, and next week as it stands."""
    today = date.fromisoformat(snapshot.as_of)
    monday = season_plan.monday_of(today)
    context = coach.build_context(snapshot)
    context.pop("planPreferences", None)
    context["review"] = {
        "today": today.isoformat(),
        "weekday": today.strftime("%A"),
        "week": _week_totals(plan),
        "days": [_day(day) for day in plan.get("days") or []],
        "seasonThisWeek": _season_week(season_plan.week_for(snapshot.season, monday)),
        "seasonNextWeek": _season_week(season_plan.week_for(snapshot.season, monday + timedelta(weeks=1))),
        "recentWeeks": season_plan.weekly_history(snapshot.activities, today, weeks=5),
        "recoveryWeek": readiness.week_read(snapshot.sleep, snapshot.wellness, today),
        "nextWeek": {**_week_totals(next_plan), "days": [_day(day) for day in next_plan.get("days") or []]},
        "nextWeekPreferences": {key: value for key, value in next_preferences.items() if key not in {"note", "weekMiles"}},
    }
    return _fit(context)


async def ask_brief(context: dict, origin: str) -> BriefReply:
    result = await coach.ask("Write this morning's brief.", context, origin, path="/brief", timeout_seconds=BRIEF_TIMEOUT_SECONDS, max_answer_chars=4000)
    payload = coach._json_object(result["answer"])
    if payload is None:
        raise coach.CoachUnavailable()
    try:
        return BriefReply.model_validate(coach._tidy(payload, {"headline": 80, "body": 450}, {"headline", "body", "call"}))
    except ValidationError:
        raise coach.CoachUnavailable() from None


async def ask_review(context: dict, origin: str) -> ReviewReply:
    result = await coach.ask("Review this week and set up the next one.", context, origin, path="/review", timeout_seconds=REVIEW_TIMEOUT_SECONDS, max_answer_chars=8000)
    payload = coach._json_object(result["answer"])
    if payload is None:
        raise coach.CoachUnavailable()
    try:
        return ReviewReply.model_validate(coach._tidy(payload, {"summary": 700, "next": 450}, {"grade", "summary", "next", "preferences"}))
    except ValidationError:
        raise coach.CoachUnavailable() from None


def review_preferences(changes: dict | None, current: dict) -> tuple[dict, list[str]] | None:
    """Coach's suggested changes merged onto next week's settings, or None if there are none or they break the planner's rules.

    Same limits as a chat proposal: never the free-text note, never the weekly asks.
    """
    if not changes:
        return None
    try:
        if not isinstance(changes, dict) or "note" in changes or "weekMiles" in changes:
            raise ValueError()
        return PlanPreferences.model_validate({**current, **changes}).model_dump(), sorted(changes)
    except (ValueError, TypeError, ValidationError):
        return None
