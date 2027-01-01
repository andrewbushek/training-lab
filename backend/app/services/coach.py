"""Explicit, bounded calls to the private subscription-backed coach service.

No prompts, model output, credentials or context are logged or persisted here.
Only numeric metrics, ISO dates and fixed vocabulary leave the cached snapshot.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit

import httpx
from starlette.concurrency import run_in_threadpool
from pydantic import ValidationError

from app.domain.course import FEET, KM_PER_MILE, course_for_coach, training_climb
from app.domain.plan_preferences import PlanPreferences
from app.domain.season import SeasonDraft, limits_for_model
from app.domain.verdict import VerdictReply, run_facts, trace_text, verdict_of
from app.domain.session_evidence import evidence
from app.garmin.weather import weather_is_current
from app.services.runtime import deployed
from app.store.memory import Snapshot

MAX_QUESTION_CHARS = 6000
MAX_REQUEST_BYTES = 48 * 1024
MAX_CONTEXT_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
COACH_TIMEOUT_SECONDS = 55
# A season is far longer than a chat reply and is written rarely.
SEASON_TIMEOUT_SECONDS = 120
RUNS_TIMEOUT_SECONDS = 100
SPORTS = {"running", "cycling", "swimming", "walking", "strength", "other"}
ACTIVITY_FIELDS = (
    "distanceMeters", "durationSeconds", "pacePerKmSeconds", "avgHr", "maxHr",
    "avgPower", "trainingLoad", "aerobicTe", "anaerobicTe", "vo2max",
    "adjPacePerKmSeconds", "cadence",
)
# Garmin sends no recovery, duration or quality sleep scores here; only the overall score.
SLEEP_FIELDS = ("totalSleepSeconds", "deepSleepSeconds", "remSleepSeconds", "overallScore")
WELLNESS_FIELDS = (
    "restingHeartRate", "hrv", "hrvWeeklyAvg", "avgStress", "bodyBatteryHigh", "bodyBatteryCharged",
    "bodyBatteryDrained", "bodyBatteryLatest", "bodyBatteryEnd", "spo2Avg", "spo2Low",
)


LOCAL_ORIGIN = re.compile(r"http://(?:127\.0\.0\.1|localhost):[0-9]{2,5}")


class CoachUnavailable(Exception):
    pass


def enabled() -> bool:
    return os.getenv("COACH_ENABLED", "false").strip().lower() == "true"


def service_origin() -> str:
    raw = os.getenv("COACH_SERVICE_URL", "").strip()
    # On a laptop, Coach can run beside the API. A deployed API only ever asks its private service.
    if not deployed() and LOCAL_ORIGIN.fullmatch(raw):
        return raw
    try:
        parsed = urlsplit(raw)
        hostname = parsed.hostname or ""
        if (
            parsed.scheme != "https" or parsed.netloc != hostname
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+run\.app", hostname)
        ):
            raise ValueError()
    except ValueError:
        raise CoachUnavailable() from None
    return f"https://{hostname}"


def _number(value):
    if type(value) not in {int, float} or abs(value) > 1_000_000_000 or not math.isfinite(value):
        return None
    return round(value, 4)


def _metrics(row: dict, fields: tuple[str, ...]) -> dict:
    return {key: number for key in fields if (number := _number(row.get(key))) is not None}


def _date(value) -> date | None:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _ground(course: dict | None, climb_per_km: float | None) -> dict:
    """The race's course beside what the athlete's own runs climb. Nothing without a course."""
    if not course:
        return {}
    usual = {} if climb_per_km is None else {"trainingClimbFtPerMile": round(climb_per_km * FEET * KM_PER_MILE, 1)}
    return {"course": {**course, **usual, "note": "Heights come from a map, so every figure is approximate."}}


def _leg_ground(race: dict) -> dict:
    """The bike and run courses of a triathlon, for the legs that have one."""
    if race.get("sport") != "triathlon":
        return {}
    legs = [{"sport": leg["sport"], **_metrics(leg, ("distanceKm",)), "course": ground} for leg in race.get("legs") or []
            if leg.get("sport") in ("cycling", "running") and (ground := course_for_coach(leg))]
    return {"legs": legs} if legs else {}


def build_context(snapshot: Snapshot) -> dict:
    end = _date(snapshot.as_of)
    if end is None:
        raise CoachUnavailable()
    start = end - timedelta(days=13)

    def recent(rows):
        for row in rows:
            if not isinstance(row, dict):
                continue
            day = _date(row.get("date"))
            if day is not None and start <= day <= end:
                yield row, day.isoformat()

    activities = []
    totals = defaultdict(lambda: {"sessions": 0, "distanceMeters": 0, "durationSeconds": 0, "trainingLoad": 0})
    for row, day in recent(snapshot.activities):
        candidate = row.get("sport")
        sport = candidate if isinstance(candidate, str) and candidate in SPORTS else "other"
        metrics = _metrics(row, ACTIVITY_FIELDS)
        matched_weather = weather_is_current(row)
        if row.get("source") == "garmin-personal-api" and not matched_weather:
            metrics.pop("adjPacePerKmSeconds", None)
        activity_context = {"date": day, "sport": sport, **metrics}
        if sport == "running":
            activity_context["actualSession"] = evidence(row)
            trace = trace_text(row.get("series") or [], points=40)
            if trace:
                activity_context["trace"] = trace
        verdict = verdict_of(row)
        if verdict:
            # What the run was, in fixed words only; the free-text summary stays in the app.
            activity_context["kind"] = verdict["kind"]
            activity_context["hard"] = verdict.get("hard")
        if matched_weather:
            activity_context["runWeather"] = {
                **_metrics(row, ("tempC", "humidityPct", "dewPointC", "windKph", "precipitationMm")),
                "basis": "Open-Meteo hourly estimate at recorded activity GPS and actual start hour; not watch observations.",
            }
        activities.append(activity_context)
        total = totals[(day, sport)]
        total["sessions"] += 1
        for key in ("distanceMeters", "durationSeconds", "trainingLoad"):
            total[key] += max(0, metrics.get(key, 0))

    def daily(rows, fields):
        by_date = {day: {"date": day, **_metrics(row, fields)} for row, day in recent(rows)}
        return [by_date[day] for day in sorted(by_date)]

    wellness = daily(snapshot.wellness, WELLNESS_FIELDS)
    # Free text such as activity names, notes, Garmin labels and editable race
    # names is deliberately excluded, even when it appears harmless.
    context = {
        "schemaVersion": 1,
        "sample": bool(snapshot.sample),
        "asOf": end.isoformat(),
        "window": {"start": start.isoformat(), "end": end.isoformat(), "days": 14},
        "goal": _metrics(snapshot.athlete, ("goalMarathonSeconds", "prMarathonSeconds", "prHalfSeconds")),
        "trainingByDayAndSport": [
            {"date": day, "sport": sport, **{key: round(value, 4) for key, value in total.items()}}
            for (day, sport), total in sorted(totals.items())
        ],
        "recentActivities": sorted(activities, key=lambda row: row["date"], reverse=True)[:28],
        "sleep": daily(snapshot.sleep, SLEEP_FIELDS),
        "wellness": wellness,
        "vo2": daily(snapshot.vo2, ("value",)),
        "predictions": daily(snapshot.predictions, ("marathon", "half", "tenK", "fiveK"))[-1:],
    }
    # The race the plan builds toward: the chosen one, or else the nearest ahead.
    from app.services.views import primary_race
    primary = primary_race(snapshot, end)
    if primary and _date(primary.get("date")):
        context["primaryRace"] = {"date": primary["date"], **_metrics(primary, ("distanceKm", "goalSeconds")), **_leg_ground(primary),
                                  **_ground(course_for_coach(primary), training_climb(snapshot.activities, end))}
    from app.services.forecast import forecast, planning_location
    location = planning_location(snapshot.athlete, snapshot.activities, end)
    if location:
        outlook = forecast(location, end, snapshot.sleep)
        if outlook.get("status") == "available":
            # Share only bounded weather options, never coordinates or editable location labels.
            context["forecastPlanning"] = {
                "timezone": outlook["timezone"],
                "locationAssumption": "User opted into recent activity GPS; not verified current or future location." if location.get("source") == "recent-activity" else "User-selected upcoming location; verify if travelling.",
                "window": outlook["window"],
                "rankingBasis": outlook["rankingBasis"],
                "retrievedAt": outlook["retrievedAt"],
                "days": outlook["days"][:7],
            }
    from app.services.meals import nutrition_context
    context["mealEstimates"] = nutrition_context(snapshot)
    if snapshot.plan_preferences:
        try:
            preferences = PlanPreferences.model_validate(snapshot.plan_preferences)
        except ValidationError:
            pass
        else:
            # Revalidate stored intent at the outbound boundary. Free-text
            # planner notes must never become external model context.
            context["planPreferences"] = preferences.model_dump(exclude={"note", "weekMiles"}, exclude_none=True)
    if len(json.dumps(context, allow_nan=False, separators=(",", ":")).encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise CoachUnavailable()
    return context


def _service_id_token(origin: str) -> str:
    if LOCAL_ORIGIN.fullmatch(origin):
        return "local"  # Same computer, so there is nobody to prove anything to.
    # google-auth uses the Cloud Run service identity via the metadata server.
    # No Firebase user token or Claude credential is passed by this backend.
    import requests
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    with requests.Session() as session:
        session.trust_env = False
        transport = Request(session=session)

        def bounded_request(*args, **kwargs):
            kwargs["timeout"] = 3
            return transport(*args, **kwargs)

        token = id_token.fetch_id_token(bounded_request, origin)
    if not isinstance(token, str) or not token:
        raise CoachUnavailable()
    return token


def build_season_context(inputs: dict) -> dict:
    """Numbers and dates only: no race name, activity names, notes or location."""
    race = inputs["race"]
    current = next((row for row in inputs["history"] if row.get("partial")), None)
    as_of = inputs["asOf"]
    # Weeks before the first recorded run are missing data, not rest: leave them out.
    complete = [row for row in inputs["history"] if not row.get("partial")]
    while complete and not complete[0]["runs"]:
        complete = complete[1:]
    context = {
        "schemaVersion": 1,
        "asOf": as_of.isoformat(),
        "todayWeekday": as_of.strftime("%A"),
        "weekStarts": [monday.isoformat() for monday in inputs["mondays"]],
        "race": {"date": inputs["raceDay"].isoformat(), "weekday": inputs["raceDay"].strftime("%A"),
                 **_metrics({**race, "goalSeconds": inputs.get("goalSeconds")}, ("distanceKm", "goalSeconds")),
                 **_ground(inputs.get("course"), inputs.get("trainingClimb"))},
        "daysToRace": (inputs["raceDay"] - as_of).days,
        "weeklyHistory": complete,
        "weeklyHistoryNote": "Recorded weeks only, oldest first. Running before the first week shown is unknown, not zero.",
        "currentWeek": current,
        "paces": {**{key: value for key, value in inputs["paces"].items() if value},
                  "note": "easyPerMile and thresholdPerMile are derived from the goal time, not measured. goalPerMile is race pace."},
        "recentRunning": inputs["recentRunning"],
        "runDaysPerWeek": inputs["runDaysPerWeek"],
        "limits": limits_for_model(inputs["basis"]),
    }
    best = _number(inputs.get("bestMarathonSeconds"))
    if best:
        context["bestMarathonSeconds"] = best
    build = {key: value for key, value in (inputs.get("prBuild") or {}).items() if _number(value)}
    if build:
        context["prBuild"] = {**build, "note": "Weekly miles in the build for their best marathon."}
    fitness = {key: value for key, value in (inputs.get("fitness") or {}).items() if _number(value) is not None}
    if fitness:
        context["trainingLoad"] = {**fitness, "note": "App estimates: fitness is a 6-week load average, form is freshness (negative is tired)."}
    if inputs.get("recoveryLowDays") is not None:
        context["recoveryLowDaysLast7"] = inputs["recoveryLowDays"]
    estimate = inputs.get("fitnessEstimate")
    if estimate and _number(estimate.get("marathonSeconds")):
        context["fitnessEstimate"] = {
            "marathonSeconds": _number(estimate["marathonSeconds"]),
            "note": "This app's own estimate from pace and heart rate; it tends to read slow." if estimate.get("source") == "estimate" else "Garmin race prediction.",
        }
    if len(json.dumps(context, allow_nan=False, separators=(",", ":")).encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise CoachUnavailable()
    return context


def build_runs_context(runs: list[dict], to_read: set[str], paces: dict, recent_running: dict, as_of: date) -> dict:
    """Each run as numbers and a pace/heart-rate trace. No names, notes or places."""
    context = {
        "schemaVersion": 1,
        "asOf": as_of.isoformat(),
        "paces": {**{key: value for key, value in paces.items() if value},
                  "note": "easyPerMile and thresholdPerMile are derived from the goal time, not measured. goalPerMile is marathon race pace."},
        "recentRunning": recent_running,
        "runs": [run_facts(run, str(run["id"]) in to_read) for run in sorted(runs, key=lambda row: (row.get("date") or "", row.get("startedAtUtc") or ""))],
    }
    if len(json.dumps(context, allow_nan=False, separators=(",", ":")).encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise CoachUnavailable()
    return context


def _clip(value, limit: int):
    """Shorten over-long text at a sentence end rather than refusing the whole answer."""
    if not isinstance(value, str) or len(value) <= limit:
        return value
    cut = value[:limit]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[:stop + 1] if stop > limit * 0.5 else cut[:limit - 1].rstrip() + "…").strip()


def _tidy(row, limits: dict[str, int], keep: set[str]):
    """Keep only known keys and clip free text. Numbers, dates and vocabulary are still checked strictly after this."""
    if not isinstance(row, dict):
        return row
    return {key: _clip(value, limits[key]) if key in limits else value for key, value in row.items() if key in keep}


def tidy_season(payload: dict) -> dict:
    week_keys = {"weekStart", "phase", "miles", "longRunMiles", "downWeek", "workout", "focus"}
    tidy = _tidy(payload, {"summary": 1200, "goalRead": 800}, {"summary", "goalRead", "weeks"})
    if isinstance(tidy.get("weeks"), list):
        tidy["weeks"] = [_tidy(week, {"workout": 220, "focus": 260}, week_keys) for week in tidy["weeks"]]
    return tidy


def tidy_runs(payload: dict) -> dict:
    tidy = _tidy(payload, {}, {"runs"})
    if isinstance(tidy.get("runs"), list):
        tidy["runs"] = [_tidy({**run, "id": str(run.get("id"))} if isinstance(run, dict) else run, {"summary": 200, "reason": 300},
                              {"id", "kind", "hard", "summary", "reason"}) for run in tidy["runs"]]
    return tidy


async def ask_runs(context: dict, origin: str) -> VerdictReply:
    """Ask Coach what each run was and return the answer only if it has the right shape."""
    result = await ask("Say what each run was.", context, origin, path="/runs", timeout_seconds=RUNS_TIMEOUT_SECONDS, max_answer_chars=16000)
    payload = _json_object(result["answer"])
    if payload is None:
        raise CoachUnavailable()
    try:
        return VerdictReply.model_validate(tidy_runs(payload))
    except ValidationError:
        raise CoachUnavailable() from None


async def ask_season(context: dict, origin: str) -> SeasonDraft:
    """Ask Coach for the season and return it only if it has the right shape."""
    result = await ask("Write the season plan to race day.", context, origin, path="/season", timeout_seconds=SEASON_TIMEOUT_SECONDS, max_answer_chars=30000)
    payload = _json_object(result["answer"])
    if payload is None:
        raise CoachUnavailable()
    try:
        return SeasonDraft.model_validate(tidy_season(payload))
    except ValidationError:
        raise CoachUnavailable() from None


async def ask(question: str, context: dict, origin: str, path: str = "/coach", timeout_seconds: float | None = None, max_answer_chars: int = 12000) -> dict:
    # Read the module constant at call time so the total deadline stays adjustable.
    timeout_seconds = COACH_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    try:
        async with asyncio.timeout(timeout_seconds):
            token = await run_in_threadpool(_service_id_token, origin)
            async with httpx.AsyncClient(timeout=httpx.Timeout(max(timeout_seconds - 5, 1), connect=5), follow_redirects=False, trust_env=False) as client:
                async with client.stream(
                    "POST", origin + path, json={"question": question, "context": context},
                    headers={"Authorization": f"Bearer {token}"},
                ) as response:
                    if response.status_code != 200:
                        raise CoachUnavailable()
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE_BYTES:
                            raise CoachUnavailable()
            payload = json.loads(body)
            answer = payload.get("answer") if isinstance(payload, dict) else None
            if not isinstance(answer, str) or not answer.strip() or len(answer) > max_answer_chars or payload.get("model") != "sonnet":
                raise CoachUnavailable()
            return {"answer": answer, "model": "sonnet"}
    except Exception:
        raise CoachUnavailable() from None


def parse_plan_proposal(answer: str, current: dict) -> tuple[str, dict]:
    """Validate model suggestions without saving or changing athlete records."""
    try:
        payload = json.loads(answer)
        if not isinstance(payload, dict) or set(payload) != {"answer", "preferences"}:
            raise ValueError()
        explanation, changes = payload["answer"], payload["preferences"]
        if not isinstance(explanation, str) or not explanation.strip() or len(explanation) > 8000:
            raise ValueError()
        if not isinstance(changes, dict) or "note" in changes:
            raise ValueError()
        preferences = PlanPreferences.model_validate({**current, **changes}).model_dump()
        return explanation, preferences
    except (ValueError, TypeError, ValidationError):
        raise CoachUnavailable() from None


def _json_object(text: str):
    """Find the model's JSON object even when it is fenced or wrapped in prose."""
    stripped = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, re.S)
    if fenced:
        stripped = fenced.group(1).strip()
    candidates = [stripped]
    start, end = stripped.find("{"), stripped.rfind("}")
    if 0 <= start < end:
        candidates.append(stripped[start:end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


# A reply that says the plan changed must carry the change, or the athlete gets nothing to accept.
_CLAIMS_CHANGE = re.compile(
    r"\b(?:i'?ve|i have|i)\s+(?:now\s+)?(?:added|switched|moved|changed|swapped|updated|put|set|kept|dropped|removed|pinned|shifted|built|made)\b"
    r"|\bhere(?:'s| is) (?:the|your) (?:updated|new|revised)\b", re.IGNORECASE)


def claims_change(answer: str) -> bool:
    return bool(_CLAIMS_CHANGE.search(answer or ""))


def interpret_reply(text: str, current: dict) -> dict:
    """Read a conversational reply that may carry a schedule proposal.

    A plain-text reply, a clarifying question, or a reply whose suggested
    preferences break the planner rules all stay a normal conversation turn.
    Nothing here saves or changes athlete records.
    """
    payload = _json_object(text)
    if payload is None:
        answer = text.strip()
        if not answer or len(answer) > 8000:
            raise CoachUnavailable()
        return {"answer": answer, "preferences": None, "weekOffset": None, "rejected": False}
    answer = payload.get("answer")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 8000 or set(payload) - {"answer", "preferences", "weekOffset"}:
        raise CoachUnavailable()
    offset = payload.get("weekOffset")
    offset = offset if type(offset) is int and offset in (0, 1) else None
    changes = payload.get("preferences")
    if changes is None or changes == {}:
        return {"answer": answer.strip(), "preferences": None, "weekOffset": offset, "rejected": False}
    try:
        if not isinstance(changes, dict) or "note" in changes or "weekMiles" in changes:
            raise ValueError()
        preferences = PlanPreferences.model_validate({**current, **changes}).model_dump()
    except ValidationError as error:
        problems = "; ".join(item.get("msg", "") for item in error.errors())[:600]
        return {"answer": answer.strip(), "preferences": None, "weekOffset": offset, "rejected": True, "problem": problems}
    except (ValueError, TypeError):
        return {"answer": answer.strip(), "preferences": None, "weekOffset": offset, "rejected": True,
                "problem": "preferences must be an object of planner keys, without note or weekMiles"}
    # "changed" lets the caller tell a total Coach asked for from one it merely carried over.
    return {"answer": answer.strip(), "preferences": preferences, "weekOffset": offset, "rejected": False, "changed": sorted(changes)}
