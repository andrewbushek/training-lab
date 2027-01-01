"""Read models for the command center. All of these are cache reads."""

from __future__ import annotations

from datetime import date, timedelta, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from app.services.mileage import running_mileage

from app.domain.format import fmt_pace_mi, miles
from app.domain.goals import goal_board
from app.domain.load import compute_pmc, daily_loads_from_activities, index_by_date, training_phase, weekly_volume
from app.domain.outliers import detect_outliers
from app.domain.plan import build_plan, pace_anchors, recent_weekly_miles
from app.domain import season as season_plan
from app.domain import workout
from app.domain.course import add_courses, course_for_coach, known_course, training_climb, without_heights
from app.domain.scenery import activity_scene, day_scene, race_board, start_point
from app.domain.verdict import effort_of, verdict_of
from app.domain.plan_preferences import PlanPreferences
from app.domain.readiness import battery_peak, day_read, describe as describe_read, week_read
from app.domain.splits import splits_from_series
from app.domain.weather import adjust_pace, weather_sentence
from app.garmin.map import RECORDING_VERSION
from app.garmin.weather import weather_is_current, weather_input
from app.services.secrets import secret_status
from app.services.forecast import forecast
from app.services import coach
from app.services.runtime import auth_required
from app.store.memory import Snapshot


def meta(snapshot: Snapshot) -> dict:
    status = secret_status()
    sync = snapshot.sync or {}
    return {
        "mode": "demo" if snapshot.sample else "live",
        "sample": snapshot.sample,
        "asOf": snapshot.as_of,
        "athleteName": snapshot.athlete.get("name") or "Training Lab",
        "secretConfigured": status["secretConfigured"],
        "secretSource": status["secretSource"],
        "authRequired": _auth_required(),
        "lastSyncAt": max(filter(None, (sync.get("finishedAt"), sync.get("currentAt"))), default=None),
        "lastSync": {
            "activities": sync.get("activities"),
            "sleepNights": sync.get("sleepNights"),
            "wellnessDays": sync.get("wellnessDays"),
            "endpoints": sync.get("endpoints") or [],
            "window": sync.get("window"),
            "partial": bool(sync.get("partial")),
            "attemptedAt": sync.get("attemptedAt"),
            "warnings": sync.get("warnings") or [],
            "retryAfterAt": sync.get("retryAfterAt"),
            "requestCount": sync.get("requestCount"),
            "progress": sync.get("progress"),
        }
        if sync
        else None,
        "tokenCached": bool(sync.get("tokenExpiresAt")),
        "tokenExpiresAt": sync.get("tokenExpiresAt"),
    }


def _auth_required() -> bool:
    return auth_required()


def _prepared(snapshot: Snapshot) -> dict:
    as_of = date.fromisoformat(snapshot.as_of)
    dates = [date.fromisoformat(item["date"]) for item in snapshot.activities if item.get("date")]
    dates += [date.fromisoformat(item["date"]) for item in snapshot.prior_loads if item.get("date")]
    dates += [date.fromisoformat(item["date"]) for item in snapshot.sleep if item.get("date")]
    if dates:
        start = min(dates)
    else:
        start = as_of - timedelta(days=42)
    loads = daily_loads_from_activities(snapshot.activities, start, as_of, snapshot.prior_loads)
    # Fitness, fatigue and form are always the app's own estimate from each
    # activity's training load: Garmin does not share its own numbers here.
    series = compute_pmc(loads)
    by_day = index_by_date(series)
    flags = detect_outliers(snapshot.activities, snapshot.wellness, snapshot.sleep, snapshot.vo2, series)
    return {"asOf": as_of, "series": series, "byDay": by_day, "flags": flags}


def today_view(snapshot: Snapshot) -> dict:
    prep = _prepared(snapshot)
    # Today shows the session only. Skip the weather lookup: it is a network
    # call on the first screen and its result is not part of this response.
    plan = _plan(snapshot, prep, {}, with_forecast=False)
    as_of = prep["asOf"]
    sleep = _latest_on_or_before(snapshot.sleep, as_of)
    wellness = _latest_on_or_before(snapshot.wellness, as_of)
    load = prep["byDay"].get(as_of.isoformat())
    goals = goal_board(snapshot.athlete, snapshot.predictions)
    recent = _recent_summaries(snapshot, prep, 8)
    races = race_board(snapshot.athlete, snapshot.activities)
    nights = []
    for offset in range(13, -1, -1):
        day = as_of - timedelta(days=offset)
        row = _exact(snapshot.sleep, day)
        nights.append(
            {
                "date": day.isoformat(),
                "score": None if not row else row.get("overallScore"),
                "recovery": None if not row else row.get("recoveryScore"),
                "hours": None if not row or not row.get("totalSleepSeconds") else round(row["totalSleepSeconds"] / 3600, 2),
            }
        )
    form = [
        {"date": row["date"], "tsb": row["tsb"], "ctl": row["ctl"], "atl": row["atl"]}
        for row in prep["series"]
        if row["date"] >= (as_of - timedelta(days=42)).isoformat()
    ]
    cutoff = (as_of - timedelta(days=21)).isoformat()
    flags = [flag for flag in prep["flags"] if flag["date"] >= cutoff]
    phase = training_phase(prep["series"])
    try:
        mileage_zone = ZoneInfo(snapshot.athlete.get("timezone") or "UTC")
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        mileage_zone = ZoneInfo("UTC")
    mileage_end = as_of.isoformat() if snapshot.sample else datetime.now(mileage_zone).date().isoformat()
    return {
        "meta": meta(snapshot),
        "runningMileage": running_mileage(snapshot.activities, mileage_end, str(mileage_zone)),
        "date": as_of.isoformat(),
        "weekday": as_of.strftime("%A"),
        "headline": plan["headline"],
        "dek": plan["dek"],
        "session": (plan["today"]["sessions"][0] if plan["today"]["sessions"] else None),
        "phase": phase,
        "sleep": _sleep_card(sleep),
        "wellness": wellness,
        "load": load,
        "goals": goals,
        "flags": flags[:4],
        "recent": recent,
        # Where the athlete trains, for a day with nothing recorded yet.
        "trainingScene": day_scene(races["trainingScene"], as_of),
        "nights": nights,
        "formSeries": form,
        "week": _week_glance(plan),
        "vo2max": _latest_vo2(snapshot, as_of),
        "raceBoard": add_courses(races, snapshot.activities, as_of),
    }


def _heat_pace_label(label: str | None, slowdown_pct: float | None) -> str | None:
    """The same pace band at the same effort in the forecast heat."""
    if not label or not slowdown_pct or slowdown_pct < 1.5:
        return None
    import re

    def slower(match):
        seconds = round((int(match.group(1)) * 60 + int(match.group(2))) * (1 + slowdown_pct / 100))
        return f"{seconds // 60}:{seconds % 60:02d}"

    adjusted = re.sub(r"\b(\d{1,2}):([0-5]\d)\b", slower, label)
    return adjusted if adjusted != label else None


def _attach_weather(plan: dict) -> None:
    """Give each upcoming day its best start, how hot it gets, and what that does to pace."""
    # Always derive decoration from the baseline, including repeat reads or cooler forecasts.
    for day in plan.get("days", []):
        for session in day.get("sessions", []):
            session.pop("heatPaceLabel", None)
            session.pop("heatWorkoutSteps", None)
    outlook = plan.get("forecast") or {}
    slowdowns = {row.get("date"): (row.get("heat") or {}).get("startSlowdownPct") or 0
                 for row in outlook.get("days") or []} if outlook.get("status") == "available" else {}
    workout.reconcile(plan, {day: pct if pct >= 1.5 else 0 for day, pct in slowdowns.items()})
    if outlook.get("status") != "available":
        return
    by_date = {row.get("date"): row for row in outlook.get("days") or []}
    hot_days = []
    for day in plan.get("days", []):
        row = by_date.get(day.get("date"))
        if day.get("relation") == "past" or not row or not row.get("heat"):
            continue
        heat, windows = row["heat"], row.get("suggestedWindows") or []
        best = windows[0] if windows else None
        slowdown = heat.get("startSlowdownPct")
        running = [s for s in day.get("sessions", []) if s.get("sport") == "running" and s.get("status") == "planned"]
        for session in running:
            adjusted = _heat_pace_label(session.get("paceLabel"), slowdown)
            if adjusted:
                session["heatPaceLabel"] = adjusted
                if session.get("workoutSegments"):
                    session["heatWorkoutSteps"] = workout.steps(session["workoutSegments"], slowdown)
                elif session.get("workoutSteps"):
                    session["heatWorkoutSteps"] = [_heat_pace_label(step, slowdown) or step for step in session["workoutSteps"]]
        if best:
            start = best["startLocal"][11:16]
            if heat["level"] == "mild":
                advice = f"Comfortable at {start}. Run your normal paces."
            else:
                cost = f" Expect to run about {slowdown:g}% slower for the same effort" if slowdown and slowdown >= 1.5 else " Pace should hold"
                later = f"; by {heat['hottestHour']} that grows to about {heat['peakSlowdownPct']:g}%." if heat.get("peakSlowdownPct") and slowdown is not None and heat["peakSlowdownPct"] - slowdown >= 2 else "."
                advice = f"Start around {start}, before the heat builds.{cost}{later} Go by effort and heart rate, not the watch pace, and drink early."
        else:
            start = None
            advice = ("No hour in your training window looks safe to run hard outside. Consider a treadmill, an earlier start than your saved time, or moving the session."
                      if heat["level"] == "extreme" else "No suitable hour in your training window. Check conditions yourself or run indoors.")
        day["weather"] = {
            "level": heat["level"], "start": start, "end": best["endLocal"][11:16] if best else None,
            "temperatureC": best["temperatureC"] if best else None, "feelsLikeC": best["feelsLikeC"] if best else None,
            "dewPointC": best.get("dewPointC") if best else None, "rainPct": best.get("precipProbabilityPct") if best else None,
            "highC": heat["highC"], "highFeelsLikeC": heat["highFeelsLikeC"], "hottestHour": heat["hottestHour"],
            "slowdownPct": slowdown, "peakSlowdownPct": heat.get("peakSlowdownPct"), "advice": advice, "basis": heat["basis"],
        }
        # A day counts as hot when its hottest hour is, even if the early start is still pleasant.
        if heat["level"] in {"hot", "very-hot", "extreme"} or heat["highFeelsLikeC"] >= 30:
            hot_days.append(day)
    if hot_days:
        highs = [d["weather"]["highFeelsLikeC"] for d in hot_days]
        starts = sorted(d["weather"]["start"] for d in hot_days if d["weather"]["start"])
        names = ", ".join(d["weekday"][:3] for d in hot_days)
        def both(celsius):
            return f"{round(celsius)} °C ({round(celsius * 9 / 5 + 32)} °F)"
        span = both(max(highs)) if round(min(highs)) == round(max(highs)) else f"{both(min(highs))} to {both(max(highs))}"
        plan["weatherSummary"] = {
            "level": "extreme" if any(d["weather"]["level"] == "extreme" for d in hot_days) else "hot",
            "text": f"Heat on {names}: it will feel like {span} at the hottest part of the day."
                    + (f" Best starts are around {starts[0]}." if starts else " No comfortable outdoor hour in your window on those days."),
        }


def weather_view(snapshot: Snapshot) -> dict:
    """Today's and this week's training weather, for screens that should not wait on the full plan."""
    plan = _plan(snapshot, _prepared(snapshot), {})
    outlook = plan.get("forecast") or {}
    today = plan.get("today") or {}
    session = next((s for s in today.get("sessions", []) if s.get("heatPaceLabel")), None)
    return {
        "meta": meta(snapshot), "status": outlook.get("status", "unavailable"), "message": outlook.get("message"),
        "locationLabel": outlook.get("locationLabel"), "timezone": outlook.get("timezone"),
        "today": today.get("weather"), "todayHeatPaceLabel": session.get("heatPaceLabel") if session else None,
        "todayHeatWorkoutSteps": session.get("heatWorkoutSteps") if session else None,
        "summary": plan.get("weatherSummary"),
        "days": [{"date": d.get("date"), "weekday": d.get("weekday"), "relation": d.get("relation"), "weather": d.get("weather")} for d in plan.get("days", [])],
    }


def _latest_vo2(snapshot: Snapshot, as_of: date) -> dict | None:
    rows = sorted((row for row in snapshot.vo2 if row.get("date") and row.get("value") and row["date"] <= as_of.isoformat()), key=lambda row: row["date"])
    if not rows:
        return None
    latest = rows[-1]
    earlier = [row for row in rows if row["date"] <= (date.fromisoformat(latest["date"]) - timedelta(days=28)).isoformat()]
    return {"value": latest["value"], "date": latest["date"], "source": getattr(snapshot, "vo2_source", None) or "garmin",
            "change28": round(latest["value"] - earlier[-1]["value"], 1) if earlier else None}


def _week_glance(plan: dict) -> dict:
    """The current Monday-to-Sunday week, trimmed to what the home screen draws."""
    days = []
    for day in plan.get("days", []):
        sessions = [{
            "sport": session.get("sport"), "title": session.get("title"), "status": session.get("status"),
            "distanceMeters": session.get("distanceMeters") or 0, "durationMinutes": session.get("durationMinutes"),
            "paceLabel": session.get("paceLabel"),
        } for session in day.get("sessions", [])]
        days.append({"date": day.get("date"), "weekday": day.get("weekday"), "relation": day.get("relation"), "sessions": sessions})
    return {
        "weekStart": plan.get("weekStart"), "targetMiles": plan.get("targetMiles"),
        "loggedMiles": plan.get("loggedMiles"), "plannedRunMiles": plan.get("plannedRunMiles"),
        "weekFeel": plan.get("weekFeel"), "days": days,
    }


def activities_view(snapshot: Snapshot, sport: str | None = None) -> dict:
    prep = _prepared(snapshot)
    rows = []
    for activity in sorted(snapshot.activities, key=lambda item: item.get("date") or "", reverse=True):
        if sport and sport != "all" and activity.get("sport") != sport:
            continue
        rows.append(_summary(activity, prep["byDay"].get(activity.get("date"))))
    return {"meta": meta(snapshot), "activities": rows}


def activity_view(snapshot: Snapshot, activity_id: str) -> dict | None:
    prep = _prepared(snapshot)
    activity = next((item for item in snapshot.activities if item.get("id") == activity_id), None)
    if activity is None:
        return None
    enriched = _with_splits(_with_adjustment(activity))
    start = start_point(enriched)
    day = date.fromisoformat(enriched["date"])
    load = prep["byDay"].get(enriched["date"])
    sleep = _exact(snapshot.sleep, day)
    wellness = _exact(snapshot.wellness, day)
    similar = []
    for other in _similar(enriched, snapshot.activities):
        summary = _summary(other, prep["byDay"].get(other.get("date")))
        if enriched.get("pacePerKmSeconds") and other.get("pacePerKmSeconds") and enriched.get("sport") == "running":
            summary["paceDeltaSecondsPerMile"] = round(
                (other["pacePerKmSeconds"] - enriched["pacePerKmSeconds"]) * 1.609344
            )
        similar.append(summary)
    # Only what is about this session. The day's other notes are on Today, Load and Recovery.
    flags = [flag for flag in prep["flags"] if flag.get("activityId") == activity_id]
    return {
        "meta": meta(snapshot),
        "activity": {
            **enriched,
            **(dict(zip(("startLat", "startLon"), start)) if start else {}),
            "verdict": verdict_of(enriched),
            "effort": effort_of(enriched),
            "scene": activity_scene(enriched, snapshot.activities),
            "highlight": _highlight(enriched),
            "routeNote": _route_note(enriched, start),
            "weatherSentence": weather_sentence(
                enriched.get("pacePerKmSeconds") if enriched.get("sport") == "running" else None,
                enriched.get("adjPacePerKmSeconds"),
                enriched.get("tempC"),
                enriched.get("dewPointC"),
                enriched.get("weather"),
                enriched.get("weatherLookup"),
            ),
            "zones": _zones(enriched.get("series") or []),
            "context": {
                "sleepScore": None if not sleep else sleep.get("overallScore"),
                # Garmin sends no recovery score here; Body Battery's peak is its recharge number.
                "bodyBattery": battery_peak(wellness),
                "sleepHours": None
                if not sleep or not sleep.get("totalSleepSeconds")
                else round(sleep["totalSleepSeconds"] / 3600, 2),
                "restingHeartRate": None if not wellness else wellness.get("restingHeartRate"),
                "hrv": None if not wellness else wellness.get("hrv"),
                "load": load,
            },
            "similar": similar,
            "flags": flags,
        },
    }


def load_view(snapshot: Snapshot, days: int = 112) -> dict:
    prep = _prepared(snapshot)
    as_of = prep["asOf"]
    start = (as_of - timedelta(days=days - 1)).isoformat()
    series = [row for row in prep["series"] if row["date"] >= start]
    current = prep["byDay"].get(as_of.isoformat()) or (series[-1] if series else None)
    flags = [flag for flag in prep["flags"] if flag["date"] >= start and flag["metric"] in {"high_acwr", "hr_pace_ratio", "vo2max_drop"}]
    return {
        "meta": meta(snapshot),
        "phase": training_phase(prep["series"]),
        "current": current,
        "series": series,
        "weekly": weekly_volume(snapshot.activities, weeks=max(8, days // 7), end=as_of),
        "flags": flags,
        "bands": {
            "tsbPeak": [-10, 5],
            "tsbBuild": [-30, -10],
            "acwrOptimal": [0.8, 1.3],
            "acwrDanger": 1.5,
        },
    }


def fitness_view(snapshot: Snapshot) -> dict:
    prep = _prepared(snapshot)
    goals = goal_board(snapshot.athlete, snapshot.predictions)
    dynamics = _latest_dynamics(snapshot.activities)
    latest_wellness = _latest_on_or_before(snapshot.wellness, prep["asOf"]) or {}
    return {
        "meta": meta(snapshot),
        "goals": goals,
        "vo2": snapshot.vo2,
        "vo2Source": getattr(snapshot, "vo2_source", None),
        "vo2Basis": getattr(snapshot, "vo2_basis", None),
        "watchVo2max": snapshot.athlete.get("watchVo2max"),
        "predictions": snapshot.predictions,
        "predictionSource": getattr(snapshot, "prediction_source", None),
        "dynamics": dynamics,
        "fitnessAge": latest_wellness.get("fitnessAge"),
        "chronologicalAge": latest_wellness.get("chronologicalAge") or snapshot.athlete.get("currentAge"),
        "prComparison": _pr_comparison(snapshot, prep),
        "ctlSeries": [
            {"date": row["date"], "ctl": row["ctl"]}
            for row in prep["series"]
            if row["date"] >= (prep["asOf"] - timedelta(days=126)).isoformat()
        ],
    }


def recovery_view(snapshot: Snapshot, days: int = 56) -> dict:
    prep = _prepared(snapshot)
    as_of = prep["asOf"]
    start = as_of - timedelta(days=days - 1)
    nights = []
    rhr_values = []
    hrv_values = []
    sleep_scores = []
    battery_peaks = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        if day > as_of:
            break
        sleep = _exact(snapshot.sleep, day) or {}
        wellness = _exact(snapshot.wellness, day) or {}
        load = prep["byDay"].get(day.isoformat()) or {}
        if wellness.get("restingHeartRate"):
            rhr_values.append(wellness["restingHeartRate"])
        if wellness.get("hrv"):
            hrv_values.append(wellness["hrv"])
        if sleep.get("overallScore") is not None:
            sleep_scores.append(sleep["overallScore"])
        peak = battery_peak(wellness)
        if peak is not None:
            battery_peaks.append(peak)
        read = day_read(sleep, wellness)
        nights.append(
            {
                "date": day.isoformat(),
                "totalSleepSeconds": sleep.get("totalSleepSeconds"),
                "deepSleepSeconds": sleep.get("deepSleepSeconds"),
                "lightSleepSeconds": sleep.get("lightSleepSeconds"),
                "remSleepSeconds": sleep.get("remSleepSeconds"),
                "awakeSeconds": sleep.get("awakeSeconds"),
                "overallScore": sleep.get("overallScore"),
                # The day's recovery read from Body Battery peak, sleep score and
                # HRV against its weekly average. Garmin sends no recovery score.
                "readiness": None if not read else {"level": read["level"], "title": read["title"], "note": read["note"], "detail": describe_read(read)},
                "restingHeartRate": wellness.get("restingHeartRate"),
                "minHeartRate": wellness.get("minHeartRate"),
                "maxHeartRate": wellness.get("maxHeartRate"),
                "hrv": wellness.get("hrv"),
                "hrvWeeklyAvg": wellness.get("hrvWeeklyAvg"),
                "hrvStatus": wellness.get("hrvStatus"),
                "avgStress": wellness.get("avgStress"),
                "bodyBatteryPeak": peak,
                "bodyBatteryEnd": wellness.get("bodyBatteryEnd"),
                "bodyBatteryCharged": wellness.get("bodyBatteryCharged"),
                "bodyBatteryDrained": wellness.get("bodyBatteryDrained"),
                "spo2Avg": wellness.get("spo2Avg"),
                "spo2Low": wellness.get("spo2Low"),
                "hydrationMl": wellness.get("hydrationMl"),
                "hydrationGoalMl": wellness.get("hydrationGoalMl"),
                "fitnessAge": wellness.get("fitnessAge"),
                "load": load.get("load"),
                "tsb": load.get("tsb"),
            }
        )
    flags = [flag for flag in prep["flags"] if flag["metric"] in {"resting_hr_spike", "recovery_low"} and flag["date"] >= start.isoformat()]
    return {
        "meta": meta(snapshot),
        "nights": nights,
        "flags": flags,
        "baselines": {
            "restingHeartRate": _avg(rhr_values),
            "hrv": _avg(hrv_values),
            "sleepScore": _avg(sleep_scores),
            "bodyBatteryPeak": _avg(battery_peaks),
            "bodyBatteryEnd": _avg([night["bodyBatteryEnd"] for night in nights if night.get("bodyBatteryEnd")]),
            "spo2Avg": _avg([night["spo2Avg"] for night in nights if night.get("spo2Avg")]),
            "hydrationMl": _avg([night["hydrationMl"] for night in nights if night.get("hydrationMl")]),
        },
        "story": _recovery_story(nights, flags),
    }


def settings_view(snapshot: Snapshot) -> dict:
    from app.domain.athlete import ATHLETE, OUTLIER, TRAINING, default_athlete

    return {
        "meta": meta(snapshot),
        "athlete": snapshot.athlete,
        "defaults": default_athlete(),
        "lockedName": "",
        "thresholds": {"training": TRAINING, "outlier": OUTLIER},
        # Races whose course the app already has, so the editor need not ask for a file.
        "knownCourses": [race["id"] for race in snapshot.athlete.get("races") or [] if race.get("id") and known_course(race)],
        "sync": meta(snapshot),
    }


def notes_view(snapshot: Snapshot) -> dict:
    notes = sorted((note for note in snapshot.notes if not note.get("deleted")), key=lambda note: note.get("createdAt") or note.get("date") or "", reverse=True)
    from app.services.energy import energy_view
    return {"meta": meta(snapshot), "notes": notes, "energy": energy_view(snapshot)}


def plan_view(snapshot: Snapshot, options: dict | None = None, week_offset: int = 0) -> dict:
    prep = _prepared(snapshot)
    plan = _plan(snapshot, prep, options or {}, week_offset=week_offset)
    plan["meta"] = meta(snapshot)
    return plan


def _race_date(race: dict | None) -> date | None:
    """The primary race date for strength tapering, or None if missing or malformed."""
    try:
        return date.fromisoformat(str((race or {}).get("date") or ""))
    except ValueError:
        return None


def primary_race(snapshot: Snapshot, as_of: date) -> dict | None:
    races = [race for race in snapshot.athlete.get("races", []) if race.get("date")]
    primary_id = snapshot.athlete.get("primaryRaceId")
    primary = next((race for race in races if race.get("id") == primary_id), None)
    if primary is None:
        future = sorted((race for race in races if race["date"] >= as_of.isoformat()), key=lambda race: race["date"])
        primary = future[0] if future else None
    return primary


def active_season(snapshot: Snapshot, as_of: date) -> dict | None:
    """The saved season, only while it still matches the primary race and that race is ahead."""
    primary = primary_race(snapshot, as_of)
    record = getattr(snapshot, "season", None)
    if not season_plan.is_current(record, primary) or primary["date"] < as_of.isoformat():
        return None
    return record


def asked_miles(snapshot: Snapshot, monday: date) -> float | None:
    """The weekly total the athlete asked for that one week, if any."""
    return (snapshot.plan_preferences.get("weekMiles") or {}).get(monday.isoformat())


def current_preferences(snapshot: Snapshot, as_of: date, week_offset: int = 0) -> dict:
    """Saved planner settings as they apply to one week.

    With a season plan, mileageMiles is the total asked for that week (usually
    none) and an old standing total no longer applies. Without a season, the
    saved total keeps carrying forward as before and weekly asks are ignored.
    """
    preferences = {key: value for key, value in snapshot.plan_preferences.items() if key in PlanPreferences.model_fields}
    if active_season(snapshot, as_of) is None:
        return preferences
    preferences["mileageMiles"] = asked_miles(snapshot, season_plan.monday_of(as_of) + timedelta(weeks=week_offset))
    return preferences


def season_inputs(snapshot: Snapshot) -> dict | None:
    """Numbers and dates Coach needs to write the season. None when no race is ahead."""
    prep = _prepared(snapshot)
    as_of = prep["asOf"]
    primary = primary_race(snapshot, as_of)
    if not primary or primary.get("sport", "running") != "running":
        return None
    try:
        race_day = date.fromisoformat(str(primary["date"]))
    except ValueError:
        return None
    mondays = season_plan.season_mondays(as_of, race_day)
    if not mondays:
        return None
    history = season_plan.weekly_history(snapshot.activities, as_of)
    basis = season_plan.basis_from_history(history)
    marathon = abs(float(primary.get("distanceKm") or 0) - 42.195) < 0.01
    # The saved marathon goal only stands in for a marathon; another distance needs its own goal.
    goal = primary.get("goalSeconds") or (snapshot.athlete.get("goalMarathonSeconds") if marathon else None)
    anchors = pace_anchors(snapshot.activities, goal if marathon else None)
    pr = _pr_comparison(snapshot, prep)
    preferences = PlanPreferences.model_validate(current_preferences(snapshot, as_of)).model_dump()
    basis["currentWeekMiles"] = next((row["miles"] for row in history if row.get("partial")), 0.0)
    load = prep["byDay"].get(as_of.isoformat()) or {}
    recovery = week_read(snapshot.sleep, snapshot.wellness, as_of)
    prediction = _latest_on_or_before(snapshot.predictions, as_of) or {}
    # What the athlete actually runs, as a check on the goal-derived paces.
    since = (as_of - timedelta(days=28)).isoformat()
    recent_runs = [row for row in snapshot.activities if row.get("sport") == "running" and since <= row.get("date", "") <= as_of.isoformat()
                   and row.get("distanceMeters") and row.get("durationSeconds")]
    recent_meters = sum(float(row["distanceMeters"]) for row in recent_runs)
    recent_pace = sum(float(row["durationSeconds"]) for row in recent_runs) / (recent_meters / 1000) if recent_meters > 1000 else None
    heart_rates = [float(row["avgHr"]) for row in recent_runs if row.get("avgHr")]
    return {
        "recentRunning": {
            "averagePacePerMile": fmt_pace_mi(recent_pace) if recent_pace else None,
            "averageHeartRate": round(sum(heart_rates) / len(heart_rates)) if heart_rates else None,
            "runs": len(recent_runs), "days": 28,
        },
        "asOf": as_of, "race": primary, "raceDay": race_day, "mondays": mondays, "history": history, "basis": basis,
        "course": course_for_coach(primary), "trainingClimb": training_climb(snapshot.activities, as_of),
        "goalSeconds": goal,
        "paces": {
            "easyPerMile": fmt_pace_mi(anchors["easy"]) if anchors.get("easy") else None,
            "thresholdPerMile": fmt_pace_mi(anchors["threshold"]) if anchors.get("threshold") else None,
            "goalPerMile": fmt_pace_mi(float(goal) / float(primary["distanceKm"])) if goal and primary.get("distanceKm") else None,
        },
        "prBuild": {"avgWeeklyMiles": pr.get("avgWeeklyMiles"), "peakWeeklyMiles": pr.get("peakWeeklyMiles")},
        "bestMarathonSeconds": snapshot.athlete.get("prMarathonSeconds"),
        "runDaysPerWeek": len(preferences.get("availableDays") or []),
        "fitness": {"fitness": load.get("ctl"), "form": load.get("tsb")},
        "recoveryLowDays": recovery.get("lowDays"),
        "fitnessEstimate": {
            "marathonSeconds": prediction.get("marathon"),
            "source": getattr(snapshot, "prediction_source", None) or "garmin",
        } if prediction.get("marathon") else None,
    }


def season_view(snapshot: Snapshot, as_of: date) -> dict:
    """What the Plan screen shows about the road to race day."""
    primary = primary_race(snapshot, as_of)
    record = getattr(snapshot, "season", None)
    current = active_season(snapshot, as_of)
    can_build = bool(primary and primary.get("sport", "running") == "running" and primary["date"] >= as_of.isoformat())
    view = {
        "available": current is not None,
        "canBuild": can_build and coach.enabled(),
        "coachEnabled": coach.enabled(),
        "stale": bool(record) and current is None and can_build,
        "raceName": (primary or {}).get("name"),
        "raceDate": (primary or {}).get("date"),
    }
    if current:
        monday = season_plan.monday_of(as_of).isoformat()
        index = next((i for i, week in enumerate(current["weeks"]) if week["weekStart"] == monday), None)
        view.update({
            "createdAt": current.get("createdAt"), "summary": current.get("summary"), "goalRead": current.get("goalRead"),
            "weeks": current["weeks"], "limitNotes": current.get("limitNotes") or [],
            "currentWeekStart": monday, "weekNumber": None if index is None else index + 1, "totalWeeks": len(current["weeks"]),
            "peakMiles": max(week["miles"] for week in current["weeks"]),
            "peakLongRunMiles": max(week["longRunMiles"] for week in current["weeks"]),
            # The race's course was added or changed after Coach wrote these weeks.
            "courseIsNew": course_for_coach(primary) not in (None, current.get("course")),
        })
    return view


def _apply_season_workout(plan: dict, season_week: dict) -> None:
    """Resolve new and already-saved season text inside the planner's day budget."""
    if plan.get("weekFeel") == "recovery" or plan.get("forcedNote") or (plan.get("preferences") or {}).get("runWorkouts") == "easy":
        return
    text = (season_week.get("workout") or "").strip()
    if not text or text.lower().rstrip(".") == "none":
        return
    spec = workout.parse(text)
    on_long_run = bool(spec and spec["kind"] == "long") or "long run" in text.lower()
    planned = [session for day in plan["days"] if day["relation"] != "past" for session in day["sessions"]
               if session.get("sport") == "running" and session.get("status") == "planned" and not session.get("race")]
    target = next((session for session in planned if (session["title"] == "Long run") == on_long_run
                   and (on_long_run or "Threshold" in session["title"])), None)
    if target is None:
        return
    if spec is None:
        target["workoutNote"] = "The saved season workout could not be fully measured. Kept the distance-bounded daily workout; review the season wording before using it."
        return
    easy = workout.pace_seconds((plan.get("anchors") or {}).get("easy"))
    if not easy:
        target["workoutNote"] = "No baseline easy pace is available to measure the season workout. Kept the daily workout."
        return
    workout.attach(plan, target, spec, easy, text)
    if season_week.get("focus"):
        target["purpose"] = season_week["focus"]
    target["fromSeason"] = True


def _plan(snapshot: Snapshot, prep: dict, options: dict, week_offset: int = 0, with_forecast: bool = True) -> dict:
    as_of = prep["asOf"]
    saved = current_preferences(snapshot, as_of, week_offset)
    # Weekly asks are the server's record; a caller's copy is never trusted.
    options = PlanPreferences.model_validate({**saved, **{key: value for key, value in options.items() if key != "weekMiles"},
                                              "weekMiles": saved.get("weekMiles") or {}}).model_dump()
    primary = primary_race(snapshot, as_of)
    # With a season plan, this week's total and long run come from it unless
    # the athlete asked for a different total for this particular week.
    week_monday = as_of - timedelta(days=as_of.weekday()) + timedelta(weeks=week_offset)
    season_week = season_plan.week_for(active_season(snapshot, as_of), week_monday)
    effective_goal = snapshot.athlete.get("goalMarathonSeconds")
    if primary and primary.get("sport", "running") == "running" and primary.get("goalSeconds") and abs(float(primary.get("distanceKm") or 0) - 42.195) < 0.01:
        effective_goal = primary["goalSeconds"]
    anchors = pace_anchors(snapshot.activities, effective_goal)
    primary_sport = (primary or {}).get("sport", "running")
    if primary and primary_sport == "running" and primary.get("goalSeconds") is not None:
        anchors["goalLabel"] = f"{fmt_pace_mi(float(primary['goalSeconds']) / float(primary['distanceKm']))} /mi"
    # Seven days of recovery reads from Body Battery peak, sleep score and HRV
    # (see app/domain/readiness.py). Garmin sends no recovery score here.
    recovery = week_read(snapshot.sleep, snapshot.wellness, as_of)
    monday=as_of - timedelta(days=as_of.weekday()) + timedelta(weeks=week_offset)
    dated={date.fromisoformat(day).strftime('%A'):distance for day,distance in options.get('datedRunMiles',{}).items() if monday.isoformat()<=day<=(monday+timedelta(days=6)).isoformat()}
    week_dates={(monday+timedelta(days=i)).isoformat() for i in range(7)}
    ride_minutes={**options.get('rideDays',{}),**{day:m for day,m in options.get('datedRides',{}).items() if day in week_dates}}
    ride_weekdays={date.fromisoformat(day).strftime('%A') for day in ride_minutes if day in week_dates}
    plan = build_plan(
        ride_minutes=ride_minutes,
        as_of=as_of,
        activities=snapshot.activities,
        load_today=prep["byDay"].get(as_of.isoformat()),
        recovery=recovery,
        anchors=anchors,
        goal_seconds=effective_goal,
        pr_comparison=_pr_comparison(snapshot, prep),
        mileage_miles=options.get("mileageMiles"),
        season_miles=season_week["miles"] if season_week else None,
        long_run_miles=season_week["longRunMiles"] if season_week else None,
        race_distance_km=float(primary["distanceKm"]) if primary and primary.get("sport", "running") == "running" and primary.get("distanceKm") else None,
        week_feel=options.get("weekFeel") or "normal",
        available_days=list(dict.fromkeys([*options.get("availableDays",[]),*dated])),
        double_days=options.get("doubleDays"),
        note=options.get("note") or "",
        run_day_miles={**options.get("runDayMiles",{}),**dated},
        full_rest_days=[d for d in options.get("fullRestDays",[]) if d not in dated and d not in ride_weekdays],
        strength_sessions=options.get("strengthSessions", 0),
        strength_equipment=options.get("strengthEquipment", "bodyweight"),
        run_workouts=options.get("runWorkouts", "balanced"),
        week_start=as_of - timedelta(days=as_of.weekday()) + timedelta(weeks=week_offset),
        strength_days=options.get("strengthDays", []),
        race_date=_race_date(primary),
    )
    plan["basis"] = {
        "asOf": as_of.isoformat(), "method": "rules-based",
        "recoveryDays": recovery["daysRead"], "recoveryLowDays": recovery["lowDays"],
        "loadAvailable": bool(prep["byDay"].get(as_of.isoformat())),
        "recentWeeklyMiles": plan.get("recentWeeklyMiles"),
        "weekOffset": week_offset,
        "message": ("The plan uses your recorded sessions, recent running miles, training load and the last seven days of recovery. "
                    "A day reads low on recovery when at least two of these are down: Body Battery peak (50 or less), "
                    "sleep score (under 60) and overnight HRV (more than 10% under its 7-day average). "
                    "Three low days in a week cut the week's miles by 30% and keep every run easy. "
                    "Saved days and distances stay as you set them. A day with nothing recorded is not counted as a missed workout. "
                    "New data can change upcoming days; finished sessions are never rewritten."),
    }
    plan["preferences"] = options
    plan["primaryRace"] = without_heights(primary)
    plan["season"] = season_view(snapshot, as_of)
    plan["seasonWeek"] = season_week
    if season_week:
        _apply_season_workout(plan, season_week)
        asked = options.get("mileageMiles")
        plan["basis"]["method"] = "season-plan"
        plan["basis"]["message"] = (
            f"This week comes from your season plan: {season_week['miles']:g} miles with a {season_week['longRunMiles']:g}-mile long run. "
            + (f"You asked for {asked:g} miles this week, so that total is used instead. " if asked is not None else "")
            + plan["basis"]["message"]
        )
    if primary:
        days_to_race = (date.fromisoformat(primary["date"]) - as_of).days
        if primary_sport == "running":
            race_intro = f"{primary['name']} is {days_to_race} days away. Goal pace is {anchors['goalLabel']} for {primary['distanceKm']:g} km. "
        else:
            legs = primary.get("legs") or []
            leg_summary = ", ".join(f"{leg['sport']} {leg['distanceKm']:g} km" for leg in legs)
            race_intro = f"{primary['name']} is {days_to_race} days away. Multisport targets are leg-specific ({leg_summary or 'legs not entered'}); no aggregate running pace is calculated. "
        plan["goalLine"] = race_intro + plan["goalLine"]
    from app.services.forecast import planning_location
    location = planning_location(snapshot.athlete, snapshot.activities, as_of)
    needs_workout_weather = any(s.get("seasonWorkout") for d in plan["days"] for s in d["sessions"])
    plan["forecast"] = forecast(location, as_of, snapshot.sleep) if with_forecast or needs_workout_weather else None
    if with_forecast or needs_workout_weather:
        _attach_weather(plan)
    # Daily maxima do not describe the planned session. Keep base pace independent of forecast.
    plan["weatherPaceGuidance"] = None
    load = prep["byDay"].get(as_of.isoformat()) or {}
    # Body Battery peak is already on a 0-100 scale; its 7-day average stands in for recovery.
    recovery_score = round(recovery["batteryPeakAverage"]) if recovery["batteryPeakAverage"] is not None else None
    training_score = max(0, min(100, round(75 - abs(float(load.get("tsb") or 0)) * 1.2)))
    components = [(training_score, 0.45)]
    if recovery_score is not None:
        components.append((recovery_score, 0.35))
    # Goal progress needs a like-for-like prediction for the selected distance.
    # A race merely existing is not evidence of progress.
    goal_progress = None
    weight = sum(item[1] for item in components)
    overall = round(sum(value * part for value, part in components) / weight)
    plan["scorecard"] = {
        "overall": overall,
        "training": training_score,
        "recovery": recovery_score,
        "goalProgress": goal_progress,
        "method": "deterministic-v1-available-components",
        "claudeEnabled": coach.enabled(),
        "message": "Claude narrative is disabled until the private coach service is configured." if not coach.enabled() else "Claude narrative is available through Ask Coach.",
    }
    return plan


def _pr_comparison(snapshot: Snapshot, prep: dict) -> dict:
    athlete = snapshot.athlete
    start = athlete.get("prBuildStart") or ""
    end = athlete.get("prBuildEnd") or ""
    logged = [
        activity
        for activity in snapshot.activities
        if activity.get("sport") == "running" and start <= activity.get("date", "") <= end
    ]
    weeks: dict[str, float] = {}
    for activity in logged:
        day = date.fromisoformat(activity["date"])
        key = (day - timedelta(days=day.weekday())).isoformat()
        weeks[key] = weeks.get(key, 0) + miles(activity.get("distanceMeters"))
    reconstructed = False
    week_rows = []
    if len(weeks) >= 4:
        # Fitness (CTL) for each logged week is the app's own estimate on file
        # for that week; Garmin's reconstructed build weeks are never sent.
        for key in sorted(weeks):
            week_end = (date.fromisoformat(key) + timedelta(days=6)).isoformat()
            ctl = [row["ctl"] for day, row in prep["byDay"].items() if key <= day <= week_end and row.get("ctl") is not None]
            week_rows.append({"week": key, "miles": round(weeks[key], 1), "ctl": round(max(ctl), 1) if ctl else None})
    else:
        reconstructed = bool(snapshot.pr_build_weeks)
        week_rows = [
            {"week": row["week"], "miles": row.get("miles"), "ctl": row.get("ctl")}
            for row in snapshot.pr_build_weeks
        ]
    mile_values = [row["miles"] for row in week_rows if row.get("miles")]
    ctl_values = [row["ctl"] for row in week_rows if row.get("ctl")]
    monday = prep["asOf"] - timedelta(days=prep["asOf"].weekday())
    recent_rows = [
        row
        for row in weekly_volume(snapshot.activities, weeks=8, end=prep["asOf"])
        if row["week"] < monday.isoformat()
    ][-4:]
    recent_avg = None
    if recent_rows:
        recent_avg = round(sum(row["runMiles"] for row in recent_rows) / len(recent_rows), 1)
    typical = recent_weekly_miles(snapshot.activities, prep["asOf"])
    current = prep["byDay"].get(prep["asOf"].isoformat())
    return {
        "label": f"{start} to {end}",
        "reconstructed": reconstructed,
        "start": start,
        "end": end,
        "raceName": athlete.get("prRaceName"),
        "avgWeeklyMiles": round(sum(mile_values) / len(mile_values), 1) if mile_values else None,
        "peakWeeklyMiles": round(max(mile_values), 1) if mile_values else None,
        "peakCtl": round(max(ctl_values), 1) if ctl_values else None,
        "recentAvgMiles": recent_avg,
        "typicalWeeklyMiles": round(typical, 1) if typical else None,
        "currentCtl": None if not current else current.get("ctl"),
        "weeks": week_rows,
    }


def _with_splits(activity: dict) -> dict:
    """Runs synced before splits were derived get an estimate from their stored series."""
    if activity.get("splits") or activity.get("sport") != "running" or not activity.get("series"):
        return activity
    splits = splits_from_series(activity["series"], activity.get("distanceMeters"))
    if not splits:
        return activity
    return {**activity, "splits": splits, "splitsSource": "series"}


def _summary(activity: dict, load: dict | None) -> dict:
    enriched = _with_splits(_with_adjustment(activity))
    splits = enriched.get("splits") or []
    start = start_point(enriched)
    return {
        "id": enriched.get("id"),
        "sport": enriched.get("sport"),
        # Coach's read of the run (or the athlete's own call) and the effort colour it implies.
        "verdict": verdict_of(enriched),
        "effort": effort_of(enriched),
        "typeKey": enriched.get("typeKey"),
        "date": enriched.get("date"),
        "name": enriched.get("name"),
        "distanceMeters": enriched.get("distanceMeters"),
        "durationSeconds": enriched.get("durationSeconds"),
        "pacePerKmSeconds": enriched.get("pacePerKmSeconds"),
        "adjPacePerKmSeconds": enriched.get("adjPacePerKmSeconds"),
        "avgHr": enriched.get("avgHr"),
        "maxHr": enriched.get("maxHr"),
        "avgPower": enriched.get("avgPower"),
        "normPower": enriched.get("normPower"),
        "trainingLoad": enriched.get("trainingLoad"),
        "trainingEffectLabel": enriched.get("trainingEffectLabel"),
        "elevationGain": enriched.get("elevationGain"),
        "tempC": enriched.get("tempC"),
        "dewPointC": enriched.get("dewPointC"),
        "conditions": enriched.get("conditions"),
        "highlight": _highlight(enriched),
        "splitPaces": [split.get("pacePerKmSeconds") for split in splits if split.get("pacePerKmSeconds")],
        "tsb": None if not load else load.get("tsb"),
        "route": _route_shape(enriched.get("polyline")),
        # Places the route on the street map. About a meter is close enough.
        "startLat": start and round(start[0], 5),
        "startLon": start and round(start[1], 5),
    }


def _route_shape(polyline, points: int = 48) -> list[list[int]] | None:
    """A small outline of the route for list thumbnails, in meters from the start."""
    if not isinstance(polyline, list) or len(polyline) < 2:
        return None
    step = max(1, (len(polyline) - 1) // (points - 1))
    picked = polyline[::step]
    if picked[-1] is not polyline[-1]:
        picked.append(polyline[-1])
    try:
        return [[round(float(point[0])), round(float(point[1]))] for point in picked]
    except (TypeError, ValueError, IndexError):
        return None


def _with_adjustment(activity: dict) -> dict:
    if activity.get("source") == "garmin-personal-api" and not weather_is_current(activity):
        # Read-only masking: never present a legacy 8 a.m. guess as run-time
        # conditions. Persisted measurements remain available for the backfill.
        copy = dict(activity)
        for key in ("tempC", "dewPointC", "humidityPct", "windKph", "conditions", "adjPacePerKmSeconds"):
            copy[key] = None
        _, reason = weather_input(activity)
        status = (activity.get("weatherLookup") or {}).get("status")
        copy["weatherLookup"] = {"status": reason or (status if status != "available" else None) or "legacy"}
        return copy
    if activity.get("sport") != "running":
        return activity
    if activity.get("adjPacePerKmSeconds"):
        return activity
    adjusted = adjust_pace(activity.get("pacePerKmSeconds"), activity.get("tempC"), activity.get("dewPointC"))
    if adjusted is None:
        return activity
    copy = dict(activity)
    copy["adjPacePerKmSeconds"] = adjusted
    return copy


def _route_note(activity: dict, start: tuple | None) -> str | None:
    """Why a session outdoors shows no map, with Garmin's last answer about it."""
    if activity.get("polyline") or not start or not activity.get("garminId") or not (activity.get("distanceMeters") or 0) > 0:
        return None
    answer = activity.get("recordingAnswer")
    if activity.get("recordingRead") == RECORDING_VERSION:
        return f"No map. {answer or 'Garmin has no route for this session.'}"
    return f"No map yet. {answer} The app asks again with the next syncs." if answer else "No map yet. It should come with one of the next syncs."


def _highlight(activity: dict) -> str:
    reps = [rep for rep in activity.get("reps") or [] if rep.get("kind") == "work" and rep.get("pacePerKmSeconds")]
    if reps:
        pace = sum(rep["pacePerKmSeconds"] for rep in reps) / len(reps)
        hrs = [rep["hr"] for rep in reps if rep.get("hr")]
        hr_bit = f" at {round(sum(hrs) / len(hrs))} bpm" if hrs else ""
        return f"Work reps averaged {fmt_pace_mi(pace)} /mi{hr_bit}."
    splits = [split for split in activity.get("splits") or [] if split.get("pacePerKmSeconds")]
    if splits and (splits[-1].get("distanceMeters") or 1000) < 500:
        splits = splits[:-1]  # a short final piece is not a kilometre
    if activity.get("sport") == "running" and len(splits) >= 8:
        last = splits[-5:]
        first = splits[: max(1, len(splits) // 2)]
        last_pace = sum(split["pacePerKmSeconds"] for split in last) / len(last)
        first_pace = sum(split["pacePerKmSeconds"] for split in first) / len(first)
        delta = round((first_pace - last_pace) * 1.609344)
        if delta >= 8:
            return f"Last 5 km averaged {fmt_pace_mi(last_pace)} /mi, {delta} sec/mi faster than the first half."
        if abs(delta) < 8:
            return f"Even effort. Last 5 km {fmt_pace_mi(last_pace)} /mi, close to the first half."
    if activity.get("sport") == "cycling" and activity.get("avgPower"):
        norm = activity.get("normPower") or activity["avgPower"]
        return f"Average {int(activity['avgPower'])} W, normalized {int(norm)} W."
    if activity.get("sport") == "running" and activity.get("avgHr") and activity.get("pacePerKmSeconds"):
        return f"Heart rate {int(activity['avgHr'])} at {fmt_pace_mi(activity['pacePerKmSeconds'])} /mi."
    return ""


def _similar(activity: dict, activities: list[dict]) -> list[dict]:
    distance = activity.get("distanceMeters") or 0
    if distance <= 0:
        return []
    rows = []
    for other in activities:
        if other.get("id") == activity.get("id") or other.get("sport") != activity.get("sport"):
            continue
        other_distance = other.get("distanceMeters") or 0
        if other_distance <= 0:
            continue
        ratio = other_distance / distance
        if 0.82 <= ratio <= 1.18:
            rows.append(other)
    rows.sort(key=lambda item: abs((item.get("distanceMeters") or 0) - distance))
    return rows[:4]


def _zones(series: list[dict]) -> dict | None:
    samples = [row for row in series if row.get("hr")]
    if len(samples) < 8:
        return None
    bins = [
        ("Z1", 0, 130),
        ("Z2", 130, 145),
        ("Z3", 145, 160),
        ("Z4", 160, 172),
        ("Z5", 172, 400),
    ]
    counts = {label: 0 for label, _, _ in bins}
    for row in samples:
        hr = row["hr"]
        for label, low, high in bins:
            if low <= hr < high:
                counts[label] += 1
                break
    total = sum(counts.values()) or 1
    return {
        "estimated": True,
        "note": "Estimated from the heart rate trace. Not a Garmin zone file.",
        "shares": [{"zone": label, "share": round(counts[label] / total, 3)} for label, _, _ in bins],
    }


def _recent_summaries(snapshot: Snapshot, prep: dict, limit: int) -> list[dict]:
    """The latest sessions, each with a photo of its place. The full log leaves photos out."""
    rows = sorted(snapshot.activities, key=lambda item: (item.get("date") or "", item.get("startedAtUtc") or ""), reverse=True)
    return [{**_summary(item, prep["byDay"].get(item.get("date"))), "scene": activity_scene(item, snapshot.activities)} for item in rows[:limit]]


def _sleep_card(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        "date": row.get("date"),
        "totalSleepSeconds": row.get("totalSleepSeconds"),
        "deepSleepSeconds": row.get("deepSleepSeconds"),
        "lightSleepSeconds": row.get("lightSleepSeconds"),
        "remSleepSeconds": row.get("remSleepSeconds"),
        "awakeSeconds": row.get("awakeSeconds"),
        # Garmin's sleep feed here has the overall score only: no recovery,
        # duration or quality sub-scores, so none are passed on.
        "overallScore": row.get("overallScore"),
        "avgRespiration": row.get("avgRespiration"),
    }


def _latest_dynamics(activities: list[dict]) -> dict | None:
    runs = [item for item in activities if item.get("sport") == "running" and item.get("cadence")]
    if not runs:
        return None
    runs.sort(key=lambda item: item.get("date") or "")
    latest = runs[-1]
    return {
        "date": latest.get("date"),
        "name": latest.get("name"),
        "cadence": latest.get("cadence"),
        "groundContactMs": latest.get("groundContactMs"),
        "strideLengthM": latest.get("strideLengthM"),
        "verticalOscCm": latest.get("verticalOscCm"),
        "verticalRatio": latest.get("verticalRatio"),
        "vo2max": latest.get("vo2max"),
    }


def _recovery_story(nights: list[dict], flags: list[dict]) -> str:
    read = [night for night in nights if night.get("readiness")]
    if not read:
        return ""
    low = [night for night in read if night["readiness"]["level"] == "low"]
    if not low:
        return (
            f"None of the {len(read)} days with Body Battery, sleep score or HRV in this window read low on recovery, "
            "so recovery is not the reason to cut the block."
        )
    last_low = low[-1]["date"]
    after = [night for night in nights if night["date"] > last_low and night.get("restingHeartRate")]
    baseline_nights = [night["restingHeartRate"] for night in nights if night.get("restingHeartRate")]
    baseline = sum(baseline_nights) / len(baseline_nights) if baseline_nights else None
    returned = None
    if baseline is not None:
        for night in after:
            if abs(night["restingHeartRate"] - baseline) <= 2 or night["restingHeartRate"] <= baseline + 1:
                returned = night
                break
    loads = [night.get("load") or 0 for night in nights if night["date"] >= low[0]["date"] and night["date"] <= (after[2]["date"] if len(after) > 2 else last_low)]
    text = (f"{len(low)} day{'s' if len(low) != 1 else ''} read low on recovery, last on {last_low}. "
            "Low means at least two of Body Battery, sleep score and HRV were down together.")
    if returned:
        text += f" Resting heart rate was back near the window average on {returned['date']}."
    if loads and max(loads) < 80:
        text += " The days right after stayed light."
    if flags:
        text += f" {len(flags)} recovery flags are open in this window."
    return text


def _exact(rows: list[dict], day: date) -> dict | None:
    key = day.isoformat()
    for row in rows:
        if row.get("date") == key:
            return row
    return None


def _latest_on_or_before(rows: list[dict], day: date) -> dict | None:
    key = day.isoformat()
    found = [row for row in rows if row.get("date") and row["date"] <= key]
    if not found:
        return None
    return sorted(found, key=lambda row: row["date"])[-1]


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 1)
