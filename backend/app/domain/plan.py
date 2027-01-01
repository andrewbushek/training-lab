"""Week prescription and the daily call.

Rules, not a language model. Past days in the current week show what happened.
Today and the days after it are prescribed from load, sleep, and the goals.
"""

from __future__ import annotations

from datetime import date, timedelta

from app.domain import workout
from app.domain.format import fmt_pace_mi, miles
from app.domain.plan_preferences import DEFAULT_DAYS
from app.domain.strength import fill_strength, LONG_RUN_METERS
from app.domain.verdict import KIND_EFFORT, KIND_LABEL, verdict_of
from app.domain.session_evidence import evidence

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _pace_band(sec_per_km: float, width_km: float = 8) -> str:
    low = sec_per_km - width_km
    high = sec_per_km + width_km
    return f"{fmt_pace_mi(low)} to {fmt_pace_mi(high)} /mi"


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def pace_anchors(activities: list[dict], goal_seconds: int | None) -> dict:
    """Easy pace from recent easy runs. Threshold pace from recent reps when they exist."""
    easy = []
    reps = []
    for activity in activities:
        if activity.get("sport") != "running":
            continue
        for rep in activity.get("reps") or []:
            if rep.get("kind") == "work" and rep.get("pacePerKmSeconds"):
                reps.append(float(rep["pacePerKmSeconds"]))
        name = (activity.get("name") or "").lower()
        pace = activity.get("pacePerKmSeconds")
        if pace and ("easy" in name or "shakeout" in name or "recovery" in name):
            easy.append(float(pace))
    goal_pace = goal_seconds / 42.195 if goal_seconds else None
    easy_pace = _median(easy[-12:]) or (goal_pace + 75 if goal_pace else None)
    if reps:
        threshold = _median(reps[-12:])
        source = "recent threshold reps"
    else:
        # Garmin's lap and split feeds are not available on this connection, so
        # workout reps never arrive from a sync. Splits worked out from samples
        # are per kilometre, not per rep, and are not treated as reps. Threshold
        # pace is set slightly faster than goal marathon pace instead.
        threshold = goal_pace * 0.975 if goal_pace else None
        source = "your marathon goal pace" if goal_pace else "no saved marathon goal"
    return {
        "easy": easy_pace,
        "threshold": threshold,
        "thresholdSource": source,
        "easyLabel": _pace_band(easy_pace, 8) if easy_pace else "No pace target",
        "thresholdLabel": _pace_band(threshold, 6) if threshold else "No pace target",
        "goalLabel": f"{fmt_pace_mi(goal_pace)} /mi" if goal_pace else "No goal set",
    }


def _on(activities: list[dict], day: str) -> list[dict]:
    return [item for item in activities if item.get("date") == day]


def _is_quality(activity: dict) -> bool:
    # Coach's read of the run, or the athlete's own call, beats Garmin's label.
    verdict = verdict_of(activity)
    if verdict is not None:
        return bool(verdict.get("hard"))
    if activity.get("reps"):
        return any(rep.get("kind") == "work" for rep in activity["reps"])
    label = (activity.get("trainingEffectLabel") or "").lower()
    # Garmin's labels for fast running; "vo2max", "anaerobic" and "sprint" were missed before.
    return any(word in label for word in ("threshold", "tempo", "vo2", "anaerobic", "sprint")) or "vo2" in (activity.get("name") or "").lower()


def _session_from_activity(activity: dict) -> dict:
    sport = activity.get("sport")
    if activity.get("typeKey") in {"strength_training", "strength"}:
        sport = "strength"
    if sport == "cycling":
        detail = "Ride already on the log."
        if activity.get("avgPower"):
            detail = f"Ride already on the log, average power {int(activity['avgPower'])} W."
        return {
            "sport": "cycling",
            "title": activity.get("name") or "Ride",
            "purpose": detail,
            "distanceMeters": activity.get("distanceMeters"),
            "paceLabel": None,
            "status": "done",
        }
    if sport != "running":
        return {
            "sport": sport or "other", "title": activity.get("name") or (sport or "Activity").title(),
            "purpose": "Already on the log.", "distanceMeters": activity.get("distanceMeters") or 0,
            "paceLabel": None, "status": "done",
            "durationMinutes": round(float(activity.get("durationSeconds") or 0) / 60),
        }
    pace = activity.get("pacePerKmSeconds")
    verdict = verdict_of(activity)
    return {
        "sport": "running",
        # Once a run has been read, say what it was instead of repeating Garmin's place name.
        "title": KIND_LABEL[verdict["kind"]] if verdict else (activity.get("name") or "Run"),
        "purpose": (verdict.get("summary") or "Already on the log.") if verdict else "Recorded run. Effort unconfirmed; share the intervals and how hard it felt, or mark the effort in run details.",
        "effort": ("hard" if verdict.get("hard") is True else KIND_EFFORT[verdict["kind"]]) if verdict else "unknown",
        "activityId": activity.get("id"),
        "distanceMeters": activity.get("distanceMeters"),
        "paceLabel": f"{fmt_pace_mi(pace)} /mi" if pace else None,
        "status": "done",
    }


def _run(title: str, meters: float, pace_label: str, purpose: str, status: str = "planned") -> dict:
    return {
        "sport": "running",
        "title": title,
        "purpose": purpose,
        "distanceMeters": round(meters),
        "paceLabel": pace_label,
        "status": status,
    }


def _ride(minutes: int, after_run: bool, long_ride: bool) -> dict:
    lead = "Ride after the run, a few hours apart if you can. " if after_run else ""
    purpose = ("Easy endurance ride. Keep it conversational the whole way; it builds aerobic fitness without the pounding of a run."
               if long_ride else
               "Easy spin. Light pedalling to loosen the legs; if it starts to feel like a workout, ease off.")
    return {
        "sport": "cycling",
        "title": "Easy endurance ride" if long_ride else "Easy spin",
        "purpose": lead + purpose,
        "distanceMeters": 0,
        "durationMinutes": int(minutes),
        "paceLabel": None,
        "status": "planned",
        "workoutSteps": [
            "Start with 10 minutes of very easy pedalling.",
            "Hold an effort where you could talk in full sentences. Easy gears, steady cadence.",
            "Skip or shorten it if the legs are heavy or it would eat into the next run. The runs come first.",
        ],
    }


def fill_rides(days: list[dict], ride_minutes: dict[str, int], race_date: date | None = None) -> list[dict]:
    """Add the asked-for easy rides to upcoming days. Runs, lifts and logged sessions stay as they are."""
    placed = []
    for row in days:
        minutes = ride_minutes.get(row["date"])
        if not minutes or row["relation"] == "past":
            continue
        if any(s.get("status") == "done" and s.get("sport") == "cycling" for s in row["sessions"]):
            continue
        if race_date and date.fromisoformat(row["date"]) == race_date:
            continue
        after_run = any(s.get("sport") == "running" for s in row["sessions"])
        ride = _ride(minutes, after_run, long_ride=minutes >= 90)
        row["sessions"] = [s for s in row["sessions"] if s.get("sport") != "rest"] + [ride]
        placed.append({"date": row["date"], "weekday": row["weekday"], "durationMinutes": int(minutes), "afterRun": after_run})
    return placed


def build_plan(
    *,
    as_of: date,
    activities: list[dict],
    load_today: dict | None,
    recovery: dict | None,
    anchors: dict,
    goal_seconds: int | None,
    pr_comparison: dict | None,
    mileage_miles: float | None = None,
    week_feel: str = "normal",
    available_days: list[str] | None = None,
    double_days: list[str] | None = None,
    note: str = "",
    run_day_miles: dict[str, float] | None = None,
    full_rest_days: list[str] | None = None,
    strength_sessions: int = 0,
    strength_equipment: str = "bodyweight",
    run_workouts: str = "balanced",
    week_start: date | None = None,
    strength_days: list[str] | None = None,
    race_date: date | None = None,
    long_run_miles: float | None = None,
    season_miles: float | None = None,
    race_distance_km: float | None = None,
    ride_minutes: dict[str, int] | None = None,
) -> dict:
    monday = week_start or (as_of - timedelta(days=as_of.weekday()))
    available = set(DEFAULT_DAYS if available_days is None else available_days)
    doubles = set(double_days or [])
    fixed = run_day_miles or {}
    full_rest = set(full_rest_days or [])
    recent = recent_weekly_miles(activities, as_of)
    if mileage_miles is not None:
        target = float(mileage_miles)
    elif season_miles is not None:
        # The season plan sets the week, but never below the distances the athlete pinned.
        target = max(float(season_miles), sum(fixed.values()))
    else:
        target = sum(fixed.values()) if fixed and set(fixed) == available else max(recent or 0, sum(fixed.values()))
    tsb = load_today["tsb"] if load_today else 0
    acwr = load_today["acwr"] if load_today else 1
    forced = None
    # `recovery` is readiness.week_read: low days need two of Body Battery peak,
    # sleep score and HRV down together; three of seven ease the week off.
    if recovery and recovery.get("easeOff"):
        target *= 0.7
        week_feel = "recovery"
        forced = (f"Recovery read low on {recovery['lowDays']} of the last 7 days (Body Battery, sleep score and HRV), "
                  "so this week is cut back by about a third and every run is easy. This is a training call, not medical advice.")
    elif tsb < -30 or (acwr or 0) > 1.5:
        target = min(target, (recent or target) * 0.85)
        week_feel = "recovery"
        forced = "You are carrying a lot of fatigue against your fitness, so this week is lighter and every run is easy."
    elif week_feel == "recovery" and mileage_miles is None:
        target *= 0.75
    elif mileage_miles is None and season_miles is None and week_feel == "hard" and (acwr or 1) < 1.2 and tsb > -25:
        cap = (recent or target) * 1.1
        target = min(target * 1.06, cap)
    elif week_feel == "sharpening" and mileage_miles is None:
        target *= 0.8

    quality_done = False
    done_run_meters = 0.0
    days = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        key = day.isoformat()
        weekday = WEEKDAYS[offset]
        actual = _on(activities, key)
        if actual and day <= as_of:
            if any(_is_quality(item) for item in actual if item.get("sport") == "running"):
                quality_done = True
            for item in actual:
                if item.get("sport") == "running":
                    done_run_meters += float(item.get("distanceMeters") or 0)
            days.append(
                {
                    "date": key,
                    "weekday": weekday,
                    "relation": "today" if day == as_of else "past",
                    "sessions": [_session_from_activity(item) for item in actual],
                }
            )
            continue
        if day < as_of:
            days.append(
                {
                    "date": key,
                    "weekday": weekday,
                    "relation": "past",
                    "sessions": [
                        {
                            "sport": "rest",
                            "title": "No activity recorded",
                            "purpose": "Nothing came through from Garmin for this day. If you ran, refresh after your watch has synced.",
                            "distanceMeters": 0,
                            "paceLabel": None,
                            "status": "unrecorded",
                        }
                    ],
                }
            )
            continue
        sessions = []
        if race_date and day == race_date:
            # Race day is the week's one fixed point; nothing else is planned on it.
            sessions = [{
                "sport": "running", "title": "Race day", "race": True, "status": "planned",
                "purpose": "This is what the season was for. Start at goal pace, not faster, and trust the taper.",
                "distanceMeters": round((race_distance_km or 0) * 1000), "paceLabel": anchors.get("goalLabel"),
            }]
        elif race_date and day > race_date:
            sessions = [{"sport": "rest", "title": "Recover", "status": "planned", "distanceMeters": 0, "paceLabel": None,
                         "purpose": "Rest or walk. No running until the legs feel normal on stairs."}]
        days.append(
            {
                "date": key,
                "weekday": weekday,
                "relation": "today" if day == as_of else "upcoming",
                "sessions": sessions,
            }
        )

    # Logged sessions, including today's, are history rather than empty capacity.
    remaining_slots = [row for row in days if row["relation"] != "past" and not row["sessions"] and row["weekday"] in available]
    target_meters = target * 1609.344
    remaining_meters = max(0.0, target_meters - done_run_meters)
    allocations: dict[str, float] = {}
    pinned = [row for row in remaining_slots if row["weekday"] in fixed]
    pinned_total = sum(fixed[row["weekday"]] * 1609.344 for row in pinned)
    pin_scale = min(1, remaining_meters / pinned_total) if pinned_total else 1
    for row in pinned:
        allocations[row["date"]] = fixed[row["weekday"]] * 1609.344 * pin_scale
    remaining_meters = max(0, remaining_meters - sum(allocations.values()))
    auto_slots = [row for row in remaining_slots if row["weekday"] not in fixed]
    long_row = next((row for row in auto_slots if row["weekday"] == "Saturday"), None)
    if long_row is None and auto_slots:
        long_row = next((row for row in auto_slots if row["weekday"] == "Sunday"), auto_slots[-1])
    if long_run_miles is not None and long_run_miles <= 0:
        # The season plan asks for no long run this week (race week).
        long_row = None
    # A pinned day as long as the long run already is the long run: never plan a second one.
    pinned_long = max((allocations[row["date"]] for row in pinned), default=0)
    if pinned_long >= min(10 * 1609.344, 0.8 * (long_run_miles or 13) * 1609.344):
        long_row = None
    friday_row = next((row for row in auto_slots if row["weekday"] == "Friday"), None)
    if friday_row and long_row and friday_row["date"] < long_row["date"] and remaining_meters > 14000 and week_feel != "recovery":
        friday_meters = min(9000, remaining_meters * 0.28)
        allocations[friday_row["date"]] = friday_meters
        remaining_meters -= friday_meters
    if long_row and remaining_meters > 0:
        # A season plan names this week's long run; otherwise repeat the recent one.
        preferred = long_run_miles * 1609.344 if long_run_miles else (recent_long_run_meters(activities, as_of) or target_meters * 0.36)
        if week_feel == "recovery":
            preferred = min(preferred, 16000)
        # 20 miles a day is the ceiling unless the season plan asks for a longer long run.
        long_meters = min(preferred, remaining_meters, max(20, long_run_miles or 0) * 1609.344)
        allocations[long_row["date"]] = long_meters
        remaining_meters -= long_meters
    other = [row for row in auto_slots if row["date"] not in allocations]
    if other and remaining_meters > 0:
        share = min(remaining_meters / len(other), 20 * 1609.344)
        for row in other:
            allocations[row["date"]] = share
            remaining_meters -= share
    # Keep the existing 20-mile maximum on every newly planned day, including
    # doubles. A constrained schedule may leave part of the target unscheduled.
    for row in auto_slots:
        if remaining_meters <= 0:
            break
        cap = 16000 if row is long_row and week_feel == "recovery" else 20 * 1609.344
        current = allocations.get(row["date"], 0)
        extra = min(max(0, cap - current), remaining_meters)
        allocations[row["date"]] = current + extra
        remaining_meters -= extra

    if pinned:
        longest = max(remaining_slots, key=lambda row: allocations.get(row["date"], 0))
        long_row = longest if allocations.get(longest["date"], 0) >= 6 * 1609.344 else None

    easy_label = anchors["easyLabel"]
    threshold_label = anchors["thresholdLabel"]
    want_quality = run_workouts == "balanced" and week_feel not in {"recovery", "sharpening"} and not quality_done and anchors.get("threshold") is not None
    quality_placed = False

    for row in days:
        if row["sessions"]:
            continue
        weekday = row["weekday"]
        if weekday not in available:
            row["sessions"] = [
                {
                    "sport": "rest",
                    "title": "Rest",
                    "purpose": "Saved full-rest day." if weekday in full_rest else "No run selected; left for rest or optional strength.",
                    "distanceMeters": 0,
                    "paceLabel": None,
                    "status": "planned",
                }
            ]
            continue
        meters = allocations.get(row["date"], 0)
        if run_workouts == "balanced" and row is long_row and meters >= 2000:
            fast_finish = week_feel != "recovery" and (tsb or 0) > -22
            purpose = "Keep the long run conversational. Use walk breaks if helpful and plan food and fluids for its duration."
            if fast_finish:
                purpose = "Keep most or all of it easy. Faster running is optional, only if it fits your established training and you feel recovered."
            row["sessions"] = [_run("Long run", meters, easy_label, purpose)]
            continue
        if want_quality and not quality_placed and weekday in {"Tuesday", "Thursday", "Friday"} and meters > 6000 and not any(item.get("sport") == "running" and _is_quality(item) and abs((date.fromisoformat(row["date"]) - date.fromisoformat(item["date"])).days) <= 1 for item in activities if item.get("date")) and (not long_row or abs((date.fromisoformat(row["date"]) - date.fromisoformat(long_row["date"])).days) > 1):
            quality_placed = True
            if weekday in doubles and (acwr or 1) < 1.25 and (tsb or 0) > -18:
                row["sessions"] = [
                    _run(
                        "Threshold, morning",
                        meters * 0.42,
                        threshold_label,
                        "Short threshold. Stop while the reps are still even.",
                    ),
                    _run(
                        "Threshold, evening",
                        meters * 0.58,
                        threshold_label,
                        "Second threshold after a real break. Easy jogging does not count as the break.",
                    ),
                ]
            else:
                row["sessions"] = [
                    _run(
                        "Threshold reps",
                        meters,
                        threshold_label,
                        f"Threshold from {anchors['thresholdSource']}. Float the recoveries. Do not turn them into a tempo.",
                    )
                ]
            continue
        if meters <= 0 or (meters < 2000 and weekday not in fixed):
            row["sessions"] = [
                {
                    "sport": "rest",
                    "title": "Rest or a walk",
                    "purpose": "No run needed to hit the mileage.",
                    "distanceMeters": 0,
                    "paceLabel": None,
                    "status": "planned",
                }
            ]
            continue
        title = "Easy aerobic"
        purpose = "Conversational. If you cannot talk, you are going too hard for this day."
        if weekday == "Friday" and long_row:
            purpose = "Easy before the long run. Four strides only if the legs feel ordinary by mile 3."
            title = "Easy, strides optional"
        if run_workouts == "balanced" and week_feel == "sharpening" and weekday == "Tuesday":
            title = "Goal-pace touches"
            purpose = f"Short repeats at {anchors['goalLabel']}, with full rest. This is sharpening, not a fitness test."
        row["sessions"] = [_run(title, meters, easy_label, purpose)]

    prior_day = _on(activities, (monday - timedelta(days=1)).isoformat())
    strength_plan = fill_strength(
        days, requested=strength_sessions, equipment=strength_equipment, full_rest=full_rest,
        week_feel=week_feel, forced_recovery=forced is not None, available=available, run_day_miles=fixed,
        prior_day_busy=any((item.get("sport") == "running" and
                           (_is_quality(item) or (item.get("distanceMeters") or 0) >= LONG_RUN_METERS)) or
                          item.get("sport") == "strength" or item.get("typeKey") in {"strength_training", "strength"}
                          for item in prior_day),
        actual_hard_dates={item["date"] for item in activities if item.get("sport") == "running" and _is_quality(item)},
        preferred_days=strength_days, race_date=race_date,
    )
    for row in days:
        for session in row["sessions"]:
            if session["sport"] != "running" or session["status"] != "planned" or session.get("race"):
                continue
            if "Threshold" in session["title"]:
                base = workout.pace_label(anchors["threshold"] * 1.609344)
                spec = workout.parse(f"3 x 3 min at {base}, 2 min jog, 1 mi warm-up and 1 mi cool-down")
                workout.apply(session, spec, (anchors.get("easy") or anchors["threshold"] + 75) * 1.609344)
            else:
                session["workoutSteps"] = [
                    "Start with 5–10 easy minutes, included in the planned distance.",
                    "Keep a conversational effort. Walk breaks are welcome; no need to chase a pace when tired.",
                    "Finish easy. Shorten or skip the session if recovery, pain, or illness makes the plan unsuitable.",
                ]
    # Rides go in last, so they never move a run or a lift.
    rides = fill_rides(days, {row["date"]: (ride_minutes or {}).get(row["date"]) or (ride_minutes or {}).get(row["weekday"])
                              for row in days if (ride_minutes or {}).get(row["date"]) or (ride_minutes or {}).get(row["weekday"])},
                       race_date=race_date)
    today_row = next((row for row in days if row["date"] == as_of.isoformat()), days[0])
    headline, dek = _headline(today_row, load_today, recovery, forced)
    lift = next((s for s in today_row["sessions"][1:] if s["sport"] == "strength" and s["status"] == "planned"), None)
    if lift and today_row["sessions"][0]["sport"] == "running":
        dek = f"{dek} Lift after the run: {lift['title'].lower()}, about {lift['durationMinutes']} min.".strip()
    run_planned = 0.0
    for row in days:
        for session in row["sessions"]:
            # The race is not training volume: the week's target is the running around it.
            if session.get("sport") == "running" and not session.get("race"):
                run_planned += float(session.get("distanceMeters") or 0)
    shortfall = max(0, target_meters - run_planned)
    schedule_note = None
    if shortfall >= 80:
        schedule_note = (
            f"{miles(shortfall):.1f} mi of this week's adjusted target remains unscheduled. "
            "Only remaining available days are used, with at most 20 mi per day; logged sessions are preserved."
        )
    uncertain = [item for item in activities if item.get("sport") == "running" and item.get("date")
                 and 0 <= (as_of - date.fromisoformat(item["date"])).days <= 2
                 and not (verdict_of(item) or {}).get("hard") and evidence(item).get("needsEffortConfirmation")]
    if uncertain:
        warning = "Recent run effort is unconfirmed. Share its intervals and perceived effort before adding another quality session; average pace is not proof it was easy."
        schedule_note = " ".join(filter(None, [schedule_note, warning]))
        for row in days:
            for session in row["sessions"]:
                if session.get("status") == "planned" and "Threshold" in session.get("title", ""):
                    session["workoutNote"] = warning
    distance_notes = []
    if pinned_total and pin_scale < 0.999:
        distance_notes.append("Requested day distances were reduced proportionally to fit the adjusted remaining weekly target. Saved requests are unchanged.")
    if fixed:
        distance_notes.append("Entered distances pin each remaining run day; blank distances share the remaining target. Logged sessions are never replaced and missed past mileage is not added back to pinned days.")
    if distance_notes:
        schedule_note = " ".join(distance_notes + ([schedule_note] if schedule_note else []))
    return {
        "strengthPlan": strength_plan,
        "rides": rides,
        "weekStart": monday.isoformat(),
        "weekFeel": week_feel,
        "forcedNote": forced,
        "targetMiles": round(target, 1),
        "loggedMiles": round(miles(done_run_meters), 1),
        "plannedRunMiles": round(miles(run_planned), 1),
        "unscheduledMiles": round(miles(shortfall), 1),
        "scheduleNote": schedule_note,
        "recentWeeklyMiles": round(recent, 1) if recent else None,
        "anchors": {
            "easy": anchors["easyLabel"],
            "threshold": anchors["thresholdLabel"],
            "thresholdSource": anchors["thresholdSource"],
            "goal": anchors["goalLabel"],
        },
        "note": note,
        "headline": headline,
        "dek": dek,
        "assessment": _assessment(load_today, target, recent, pr_comparison, week_feel, forced),
        "watch": _watch(load_today, anchors),
        "goalLine": (
            f"Marathon goal: {anchors['goalLabel']}. Threshold: {anchors['thresholdLabel']}, "
            f"from {anchors['thresholdSource']}."
        ),
        "days": days,
        "prComparison": pr_comparison,
        "today": today_row,
    }


def recent_weekly_miles(activities: list[dict], as_of: date) -> float | None:
    """Mean of recent complete weeks, ignoring weeks that were clearly cut back.

    A down week should not become the new normal. The current week is excluded
    because it is still in progress.
    """
    monday = as_of - timedelta(days=as_of.weekday())
    start = monday - timedelta(days=7 * 6)
    totals: dict[str, float] = {}
    for activity in activities:
        if activity.get("sport") != "running":
            continue
        day = date.fromisoformat(activity["date"])
        if day < start or day >= monday:
            continue
        week = (day - timedelta(days=day.weekday())).isoformat()
        totals[week] = totals.get(week, 0.0) + miles(activity.get("distanceMeters"))
    values = [totals[key] for key in sorted(totals)]
    if not values:
        return None
    if len(values) >= 4:
        ordered = sorted(values)
        midpoint = ordered[len(ordered) // 2]
        kept = [value for value in values if value >= midpoint * 0.75]
        values = kept if len(kept) >= 3 else ordered[-3:]
    return sum(values) / len(values)


def recent_long_run_meters(activities: list[dict], as_of: date) -> float | None:
    longs = [
        activity
        for activity in activities
        if activity.get("sport") == "running"
        and activity.get("date", "") < as_of.isoformat()
        and (activity.get("distanceMeters") or 0) >= 18000
    ]
    longs = sorted(longs, key=lambda activity: activity["date"])[-4:]
    if not longs:
        return None
    distances = sorted(activity["distanceMeters"] for activity in longs)
    return distances[len(distances) // 2]


def tsb_bit(load: dict | None) -> str:
    if not load:
        return ""
    parts = [f"Form {load['tsb']:+.0f}"]
    if load.get("acwr") is not None:
        parts.append(f"load ratio {load['acwr']:.2f}")
    return " ".join(parts) + "."


def _headline(today_row: dict, load: dict | None, recovery: dict | None, forced: str | None) -> tuple[str, str]:
    session = (today_row.get("sessions") or [{}])[0]
    title = (session.get("title") or "Rest").lower()
    if session.get("status") == "done":
        done = f"{session.get('title') or 'Today'} is already logged."
        if tsb_bit(load):
            done = done + " " + tsb_bit(load)
        return done, session.get("purpose") or ""
    tsb = load["tsb"] if load else None
    acwr = load["acwr"] if load else None
    bits = []
    if tsb is not None:
        bits.append(f"Form {tsb:+.0f}")
    if acwr is not None:
        bits.append(f"load ratio {acwr:.2f}")
    if recovery and recovery.get("lowDays"):
        bits.append(f"Low recovery on {recovery['lowDays']} of the last 7 days")
    context = ". ".join(bits)
    lead = f"{context}. " if context else ""
    purpose = session.get("purpose") or ""
    if forced and "stop" in (forced or "").lower():
        return "Back off. The load ratio says so.", forced
    if "threshold" in title:
        return "Quality today. Keep the reps even.", f"{lead}{purpose}".strip()
    if "long" in title:
        return "Long run today. Start easier than you want.", f"{lead}{purpose}".strip()
    if "easy" in title:
        return "Easy today. Leave the workout for its day.", f"{lead}{purpose}".strip()
    if session.get("sport") == "strength":
        return "Strength suggested today. Keep it comfortable.", purpose
    if session.get("sport") == "cycling":
        return "Ride today. Save the run impact.", f"{lead}{purpose}".strip()
    return "Rest today.", lead.strip() or "Nothing in the plan needs a session."


def _assessment(load, target, recent, pr_comparison, week_feel, forced) -> str:
    ctl = f"{load['ctl']:.0f}" if load else "unknown"
    tsb = f"{load['tsb']:+.0f}" if load else "unknown"
    acwr = f"{load['acwr']:.2f}" if load and load.get("acwr") is not None else "unknown"
    recent_bit = f" Recent run average is {recent:.0f} mi/week." if recent else ""
    pr_bit = ""
    if pr_comparison and pr_comparison.get("avgWeeklyMiles"):
        dates = f" ({pr_comparison['start']} to {pr_comparison['end']})" if pr_comparison.get("start") and pr_comparison.get("end") else ""
        pr_bit = (
            f" Your best-race build{dates} averaged {pr_comparison['avgWeeklyMiles']:.0f} mi/week"
            f" and peaked at {pr_comparison['peakWeeklyMiles']:.0f}."
        )
    lead = forced + " " if forced else ""
    return (
        f"{lead}Fitness is {ctl}, form is {tsb} (negative means tired) and your load ratio is {acwr}. "
        f"This {week_feel} week is set around {target:.0f} miles.{recent_bit}{pr_bit}"
    )


def _watch(load, anchors) -> str:
    return (
        f"Easy days stay in {anchors['easyLabel']}. "
        f"Threshold, when it is on the week, stays in {anchors['thresholdLabel']}. "
        "If resting heart rate is up another 5 bpm in the morning, drop the quality and keep the easy run short."
    )
