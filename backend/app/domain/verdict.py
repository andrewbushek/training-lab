"""What a run was: easy, recovery, long, a workout or a race.

Garmin's own label only describes runs started as Garmin workouts, so Coach
(Claude) reads each run's pace and heart-rate trace once and says what it was.
The athlete can overrule it with one tap. Nothing here calls a model.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal
import hashlib
import json
import math
from app.domain.session_evidence import evidence

from pydantic import BaseModel, ConfigDict, Field

VERSION = 2
Kind = Literal["easy", "recovery", "long", "workout", "race", "unknown"]
KIND_LABEL = {"unknown": "Run · effort unconfirmed", "easy": "Easy run", "recovery": "Recovery run", "long": "Long run", "workout": "Workout", "race": "Race"}
# The effort colour used across the app (frontend/lib/effort.ts).
KIND_EFFORT = {"unknown": "unknown", "easy": "easy", "recovery": "easy", "long": "long", "workout": "hard", "race": "hard"}
MAX_PER_REQUEST = 8
LOOKBACK_DAYS = 28
TRACE_POINTS = 80
MIN_METERS = 800


class RunVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=40)
    kind: Kind
    # Hard means real fast running that needs recovery: reps, tempo, a fast finish or a race.
    hard: bool | None
    summary: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=300)


class VerdictReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runs: list[RunVerdict] = Field(max_length=MAX_PER_REQUEST * 2)


def evidence_key(activity: dict) -> str:
    fields = {key: activity.get(key) for key in ("durationSeconds", "distanceMeters", "splits", "series", "reps", "aerobicTe", "anaerobicTe")}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()[:16]


def verdict_of(activity: dict) -> dict | None:
    saved = activity.get("verdict")
    saved = saved if isinstance(saved, dict) and saved.get("kind") in KIND_LABEL else None
    if saved and saved.get("source") == "you":
        return saved
    actual = evidence(activity)
    if actual.get("hard") is True:
        if saved and saved.get("hard") is True:
            return saved
        intervals = actual.get("intervalCount", 0)
        summary = (f"{intervals} sustained faster segments, about {actual['workMinutes']:g} min of work; overall pace includes easier running."
                   if intervals else "High-effort run from recorded training effect; average pace does not make it easy.")
        return {"kind":"workout", "hard":True, "summary":summary, "reason":"Actual session evidence; this does not prove the planned workout was completed.", "source":"evidence", "version":VERSION}
    if saved and saved.get("source") == "coach" and saved.get("hard") is not True and (actual.get("needsEffortConfirmation") or saved.get("kind") == "unknown"):
        return {**saved, "kind":"unknown", "hard":None, "summary":"Effort unconfirmed. Share the intervals and how hard it felt, or mark this run's effort.", "reason":"Overall average pace cannot distinguish easy running from intervals or heat stress."}
    return saved


def effort_of(activity: dict) -> str | None:
    verdict = verdict_of(activity)
    return ("hard" if verdict.get("hard") is True else KIND_EFFORT[verdict["kind"]]) if verdict else ("unknown" if activity.get("sport") == "running" else None)


def needs_read(activity: dict) -> bool:
    saved = activity.get("verdict")
    if not isinstance(saved, dict): return True
    if saved.get("source") == "you": return False
    if saved.get("source") != "coach": return False
    if saved.get("version") != VERSION:
        return saved.get("kind") in {"easy", "recovery", "unknown"}
    return saved.get("evidenceKey") != evidence_key(activity)


def pending(activities: list[dict], as_of: date, limit: int = MAX_PER_REQUEST) -> list[dict]:
    """Recent runs nobody has read yet, newest first."""
    since = (as_of - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = [
        row for row in activities
        if row.get("sport") == "running" and row.get("id") and since <= str(row.get("date") or "") <= as_of.isoformat()
        and float(row.get("distanceMeters") or 0) >= MIN_METERS and needs_read(row)
    ]
    rows.sort(key=lambda row: (row.get("date") or "", row.get("startedAtUtc") or ""), reverse=True)
    return rows[:limit]


def with_same_day(chosen: list[dict], activities: list[dict]) -> list[dict]:
    """Add already-read runs from the same days, so a warm-up, a rep and a cool-down are judged together."""
    days = {row.get("date") for row in chosen}
    ids = {str(row.get("id")) for row in chosen}
    extra = [row for row in activities if row.get("sport") == "running" and row.get("date") in days and str(row.get("id")) not in ids
             and float(row.get("distanceMeters") or 0) >= MIN_METERS]
    return chosen + extra[:MAX_PER_REQUEST]


def _pace(seconds_per_km) -> str | None:
    if type(seconds_per_km) not in (int, float) or not math.isfinite(seconds_per_km) or seconds_per_km <= 0 or seconds_per_km > 1500:
        return None
    per_mile = round(seconds_per_km * 1.609344)
    return f"{per_mile // 60}:{per_mile % 60:02d}"


def trace_text(series: list[dict], points: int = TRACE_POINTS) -> str | None:
    """A compact pace and heart-rate trace: 'minute pace-per-mile heart-rate' per line.

    Text keeps the request small; a walk or a stop shows as '-' for pace.
    """
    rows = [row for row in series or [] if isinstance(row, dict) and type(row.get("t")) in (int, float) and math.isfinite(row["t"])]
    if len(rows) < 8:
        return None
    start = rows[0]["t"]
    step = max(1, len(rows) // points)
    lines = []
    for index in range(0, len(rows), step):
        chunk = rows[index:index + step]
        paces = [row["pace"] for row in chunk if type(row.get("pace")) in (int, float) and 120 < row["pace"] < 1500]
        rates = [row["hr"] for row in chunk if type(row.get("hr")) in (int, float) and math.isfinite(row["hr"]) and 40 <= row["hr"] <= 230]
        minute = (chunk[0]["t"] - start) / 60000
        pace = _pace(sum(paces) / len(paces)) if paces else None
        rate = round(sum(rates) / len(rates)) if rates else None
        lines.append(f"{minute:.1f} {pace or '-'} {rate if rate is not None else '-'}")
    return "\n".join(lines)


def run_facts(activity: dict, to_read: bool) -> dict:
    """Numbers only. No name, notes or place."""
    facts = {
        "id": str(activity["id"]),
        "date": activity.get("date"),
        "read": to_read,
        "miles": round(float(activity.get("distanceMeters") or 0) / 1609.344, 2),
        "minutes": round(float(activity.get("durationSeconds") or 0) / 60, 1),
    }
    started = activity.get("startedAtUtc")
    if isinstance(started, str) and len(started) <= 30:
        facts["startedAtUtc"] = started
    pace = _pace(activity.get("pacePerKmSeconds"))
    if pace:
        facts["averagePacePerMile"] = pace
    for source, target in (("avgHr", "averageHeartRate"), ("maxHr", "peakHeartRate")):
        if type(activity.get(source)) in (int, float) and math.isfinite(activity[source]):
            facts[target] = round(activity[source])
    splits = [_pace(split.get("pacePerKmSeconds")) for split in activity.get("splits") or [] if isinstance(split, dict)]
    if any(splits):
        facts["lapPacesPerMile" if activity.get("splitsSource") == "laps" else "kilometreSplitPacesPerMile"] = " ".join(split or "-" for split in splits[:60])
    trace = trace_text(activity.get("series") or [])
    if trace:
        facts["trace"] = trace
    facts["actualSession"] = evidence(activity)
    return facts


def stamped(verdict: RunVerdict, at: str, activity: dict | None = None) -> dict:
    if activity is not None:
        actual = evidence(activity)
        if actual.get("hard") is True:
            resolved = verdict_of({**activity, "verdict": None})
            return {**resolved, "source":"coach", "at":at, "evidenceKey":evidence_key(activity)}
        if verdict.kind == "unknown" or actual.get("coverage", 0) < .7 or (verdict.hard is not True and actual.get("needsEffortConfirmation")):
            verdict = RunVerdict(id=verdict.id, kind="unknown", hard=None, summary="Effort unconfirmed. Share the intervals and how hard it felt, or mark this run's effort.", reason="Average pace alone is insufficient.")
    return {"kind": verdict.kind, "hard": verdict.hard, "summary": verdict.summary.strip(), "reason": verdict.reason.strip(),
            "source": "coach", "at": at, "version": VERSION, **({"evidenceKey":evidence_key(activity)} if activity is not None else {})}


def overruled(activity: dict, hard: bool, at: str) -> dict:
    """The athlete's own call. Coach's description is kept when it still fits."""
    current = activity.get("verdict") or {}
    if hard:
        kind = current["kind"] if current.get("kind") in {"workout", "race"} else "workout"
    else:
        long_run = float(activity.get("distanceMeters") or 0) >= 25000
        kind = current["kind"] if current.get("kind") in {"easy", "recovery", "long"} else ("long" if long_run else "easy")
    same = bool(current) and type(current.get("hard")) is bool and current["hard"] == hard
    return {"kind": kind, "hard": hard,
            "summary": current.get("summary") if same and current.get("summary") else ("You marked this as a hard session." if hard else "You marked this as an easy run."),
            "reason": current.get("reason", "") if same else "", "source": "you", "at": at, "version": VERSION}
