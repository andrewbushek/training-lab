"""Bounded, resumable pull. Completed work survives rate/budget/deadline stops."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta

from app.domain.athlete import SYNC
from app.garmin.client import GarminPersonalApiError, PersonalApiClient, SyncStopped, SyncStopReason
from app.garmin.fit import Found, route_from
from app.garmin.map import (
    ACTIVITY_MAPPING_VERSION, RECORDING_VERSION, WEATHER_VERSION, activity_patch, add_route, map_activity_summary, map_body_battery_report, map_details_track, map_fitness_age,
    map_hydration, map_splits, map_prediction, map_sleep_record, map_spo2, map_vo2, map_wellness, splits_from_details,
)

DETAIL_READS_PER_SYNC = 6
# Someone is waiting for the sync, so routes only get the time that is left, but always a few.
RECORDING_READS_PER_SYNC = 8
RECORDINGS_ANYWAY = 3
RECORDINGS_UNTIL_SECONDS = 60
# Garmin doesn't always answer. A session's details and its route are asked for again on
# later syncs, a couple of them each time, before the app settles for what it has.
TRIES = 10
RETRIES_PER_SYNC = 2
REFUSALS = 3  # in one sync, before it stops asking for recordings: they may not be open to this key

from app.garmin.weather import attach_weather as _attach_weather, weather_input, weather_is_current


def empty_pull(start: date, end: date, resume: dict | None = None) -> dict:
    checkpoint = deepcopy(resume or {})
    checkpoint.setdefault("activityOffset", 0)
    checkpoint.setdefault("activitiesDone", False)
    checkpoint.setdefault("completed", [])
    checkpoint.setdefault("mappingVersion", ACTIVITY_MAPPING_VERSION)
    checkpoint.setdefault("weatherMappingVersion", WEATHER_VERSION)
    return {
        "activities": [], "sleep": [], "wellness": [], "vo2": [], "predictions": [],
        "endpointNotes": [], "start": start.isoformat(), "end": end.isoformat(),
        "partial": False, "warnings": [], "retryAfterSeconds": None, "coreRead": False,
        "checkpoint": checkpoint,
    }


def mark_interrupted(pulled: dict, exc: SyncStopped) -> dict:
    pulled["partial"] = True
    pulled["warnings"] = list(dict.fromkeys([*pulled["warnings"], exc.reason.value]))
    pulled["retryAfterSeconds"] = exc.retry_after_seconds
    return pulled


def _as_list(payload, *keys) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in keys:
            if isinstance(payload.get(key), list):
                return payload[key]
        return [payload]
    return []


def _update(rows: list[dict], row: dict, key: str = "date") -> None:
    clean = activity_patch(row) if key == "id" else {field: value for field, value in row.items() if value not in (None, "", [])}
    existing = next((item for item in rows if item[key] == row[key]), None)
    if existing is None:
        rows.append(clean)
    else:
        existing.update(clean)


def _in_turn(rows: list[dict], tries: str) -> list[dict]:
    """New ones first, except for a few that went unanswered: none is lost, and none holds up the rest."""
    again, new = [row for row in rows if row.get(tries)], [row for row in rows if not row.get(tries)]
    return [*again[:RETRIES_PER_SYNC], *new, *again[RETRIES_PER_SYNC:]]


def _chunks(start: date, end: date):
    cursor = end
    while cursor >= start:
        first = max(start, cursor - timedelta(days=27))
        yield first, cursor
        cursor = first - timedelta(days=1)


def pull_window(client: PersonalApiClient, start: date, end: date, resume: dict | None = None, existing_activities: list[dict] | None = None) -> dict:
    pulled = empty_pull(start, end, resume)
    checkpoint = pulled["checkpoint"]
    completed = set(checkpoint["completed"])
    activities = {str(row["id"]): deepcopy(row) for row in existing_activities or [] if start.isoformat() <= row.get("date", "") <= end.isoformat()}

    def run(name, fetch, mapper=None, target=None, keys=(), optional=False):
        if name in completed:
            return
        family = name.split(":", 1)[0]
        try:
            payload = fetch()
        except GarminPersonalApiError as exc:
            if isinstance(exc, SyncStopped) or exc.status_code in {401, 403} or not optional:
                raise
            pulled["warnings"] = list(dict.fromkeys([*pulled["warnings"], "optional_unavailable"]))
            pulled["endpointNotes"].append({"name": family, "ok": False, "status": exc.status_code})
        else:
            if mapper and target is not None:
                for raw in _as_list(payload, *keys):
                    if isinstance(raw, dict) and (row := mapper(raw)) and row.get("date"):
                        _update(target, row)
            pulled["endpointNotes"].append({"name": family, "ok": True})
        completed.add(name)
        checkpoint["completed"] = sorted(completed)

    def second_look(garmin_id):
        """Without a usable recording, Garmin's details may still have the route."""
        try:
            return map_details_track(client.get_activity_details(garmin_id, route=True))[0]
        except SyncStopped:
            raise
        except GarminPersonalApiError:
            return []

    fresh = not checkpoint["activitiesDone"]
    try:
        while not checkpoint["activitiesDone"]:
            offset = checkpoint["activityOffset"]
            page = client.search_activities(offset, 20, start.isoformat(), end.isoformat()) or []
            if isinstance(page, dict):
                page = page.get("activities") or page.get("activityList") or []
            for raw in page:
                if isinstance(raw, dict) and (row := map_activity_summary(raw)) and row.get("date"):
                    activities[row["id"]] = {**activities.get(row["id"], {}), **activity_patch(row)}
                    _update(pulled["activities"], activities[row["id"]], "id")
            checkpoint["activityOffset"] += len(page)
            checkpoint["activitiesDone"] = len(page) < 20

        # Core bulk data precedes optional enrichment; newest chunks arrive first.
        chunks = list(_chunks(start, end))
        for first, last in chunks:
            a, b = first.isoformat(), last.isoformat()
            for family, fetch, mapper, target, keys, optional in (
                ("sleep", lambda: client.get_sleep_summaries(a, b), map_sleep_record, pulled["sleep"], ("dailySleepDTO", "sleepSummaries", "items"), False),
                ("daily", lambda: client.get_daily_summaries(a, b), lambda raw: map_wellness(raw, None), pulled["wellness"], ("data", "summaries", "items"), False),
                ("hrv", lambda: client.get_hrv_summaries(a, b), lambda raw: map_wellness(None, raw), pulled["wellness"], ("hrvSummaries", "items"), True),
            ):
                run(f"{family}:{a}:{b}", fetch, mapper, target, keys, optional)
        checkpoint["coreComplete"] = True
        # The training data is current now, even if one of the extras below stops the sync early.
        pulled["coreRead"] = fresh

        for first, last in chunks:
            a, b = first.isoformat(), last.isoformat()
            run(f"body-battery:{a}:{b}", lambda: client.get_body_battery(a, b), map_body_battery_report, pulled["wellness"], ("bodyBatteryDailyReportList", "reports", "items"), True)
            run(f"hydration:{a}:{b}", lambda: client.get_hydration(a, b), map_hydration, pulled["wellness"], ("hydration", "items"), True)
        # Garmin's split and lap endpoints always return 404 on this connection,
        # so they are not called. The detail read gives the effort trace and
        # per-kilometre splits worked out from its samples. Spend the requests
        # on up to six of the newest activities that still lack one.
        # Activity-list summaries already carry the core metrics, so there is
        # no per-activity summary read either.
        needs_details = [
            row for row in sorted(activities.values(), key=lambda row: (row.get("date", ""), row["id"]), reverse=True)
            if row.get("garminId") and not row.get("series") and not row.get("detailsChecked") and (row.get("distanceMeters") or 0) > 0
        ]
        for activity in _in_turn(needs_details, "detailsTries")[:DETAIL_READS_PER_SYNC]:
            garmin_id, tries = activity["garminId"], activity.get("detailsTries") or 0

            def details():
                # Counted first, so an unanswered question is remembered.
                activity["detailsTries"] = tries + 1
                if tries + 1 >= TRIES:
                    activity["detailsChecked"] = True
                _update(pulled["activities"], activity, "id")
                payload = client.get_activity_details(garmin_id)
                points, series = map_details_track(payload)
                add_route(activity, points)
                if series:
                    activity["series"] = series
                native_laps = map_splits(payload) if isinstance(payload, dict) and payload.get("lapDTOs") else []
                splits = (native_laps or splits_from_details(payload)) if activity.get("sport") == "running" else []
                if splits:
                    activity["splits"] = splits
                    activity["splitsSource"] = "laps" if native_laps else "samples"
                # A read that came back without samples is not retried every sync.
                activity["detailsChecked"] = True
                _update(pulled["activities"], activity, "id")

            run(f"activity-details:{garmin_id}:{tries}", details, optional=True)
        # The route is in the original recording, which the detail read may leave
        # out. Newest day first, its longest session before its warm-up, and a few
        # older ones each time until all are read.
        everything = {**{str(row["id"]): row for row in existing_activities or []}, **activities}
        needs_route = [
            row for row in sorted(everything.values(), key=lambda row: (row.get("date") or "", row.get("distanceMeters") or 0), reverse=True)
            if row.get("garminId") and (row.get("distanceMeters") or 0) > 0 and not row.get("polyline") and row.get("recordingRead") != RECORDING_VERSION
        ]
        refused = 0
        for count, row in enumerate(_in_turn(needs_route, "recordingTries")[:RECORDING_READS_PER_SYNC]):
            if refused >= REFUSALS or (count >= RECORDINGS_ANYWAY and client.budget.elapsed() > RECORDINGS_UNTIL_SECONDS):
                break
            activity = deepcopy(row)
            garmin_id, tries = activity["garminId"], activity.get("recordingTries") or 0

            def recording():
                nonlocal refused
                outdoors, failed = activity.get("startLat") is not None, None
                try:
                    found = route_from(client.get_recording(garmin_id))
                except SyncStopped as exc:
                    if exc.reason is SyncStopReason.RATE_LIMITED:
                        activity["recordingAnswer"] = "Garmin asked the app to slow down."
                        _update(pulled["activities"], activity, "id")
                    raise
                except GarminPersonalApiError as exc:
                    failed = exc
                    refused += exc.status_code in {401, 403}
                    # A session typed in by hand, or done indoors, has no recording.
                    found = Found([], f"Garmin answered with error {exc.status_code}." if exc.status_code else "Garmin didn’t answer in time.", exc.status_code == 404 and not outdoors)
                points = found.points
                if not points:
                    # Kept before the next question, which may be the one that stops this sync.
                    activity["recordingAnswer"] = found.reason
                    _update(pulled["activities"], activity, "id")
                    if outdoors:
                        points = second_look(garmin_id)
                add_route(activity, points)
                activity["recordingTries"] = tries + 1
                if points or found.final or tries + 1 >= TRIES:
                    activity["recordingRead"] = RECORDING_VERSION
                if activity["id"] in activities:
                    activities[activity["id"]] = activity
                _update(pulled["activities"], activity, "id")
                if failed and not found.final and not points:
                    # Without its status: a refused recording must not end the whole sync.
                    status = None if failed.status_code in {401, 403} else failed.status_code
                    raise GarminPersonalApiError(str(failed), status_code=status, path=failed.path, stage=failed.stage)

            run(f"activity-recording:{garmin_id}:{RECORDING_VERSION}.{tries}", recording, optional=True)
        # Weather backfill has its own queue, not just the newest three
        # activities forever. Each call attempts at most three weather reads,
        # then preserves a checkpoint for the next user-triggered refresh.
        weather_candidates = []
        for activity in sorted(activities.values(), key=lambda row: (row.get("date", ""), row["id"]), reverse=True):
            if not activity.get("garminId") or weather_is_current(activity):
                continue
            _, reason = weather_input(activity)
            if reason:
                activity["weatherLookup"] = {"status": reason}
                _update(pulled["activities"], activity, "id")
                continue
            task = f"weather-v{WEATHER_VERSION}:{activity['garminId']}"
            if task not in completed:
                weather_candidates.append((task, activity))
        for task, activity in weather_candidates[:3]:
            def weather():
                try:
                    _attach_weather(client, activity)
                finally:
                    _update(pulled["activities"], activity, "id")
            run(task, weather, optional=True)
        # Last, because a sync that is cut short should have the newest sessions first.
        for path, name, mapper, target in (
            (f"/metrics-service/metrics/maxmet/daily/{start.isoformat()}/{end.isoformat()}", "maxmet", map_vo2, pulled["vo2"]),
            ("/metrics-service/metrics/racepredictions/latest", "racepredictions", map_prediction, pulled["predictions"]),
        ):
            run(name, lambda: client.get(path), mapper, target, ("metrics", "items", "allMetrics"), True)

        for offset in range(min(7, (end - start).days + 1)):
            day = (end - timedelta(days=offset)).isoformat()
            run(f"spo2:{day}", lambda: client.get_spo2(day), map_spo2, pulled["wellness"], optional=True)
            run(f"fitness-age:{day}", lambda: client.get_fitness_age(day), map_fitness_age, pulled["wellness"], optional=True)
        remaining = sum(task not in completed for task, _ in weather_candidates)
        pulled["weatherRemaining"] = remaining
        if remaining:
            pulled["partial"] = True
            pulled["warnings"] = list(dict.fromkeys([*pulled["warnings"], "weather_backfill"]))
            pulled["retryAfterSeconds"] = 60
    except SyncStopped as exc:
        mark_interrupted(pulled, exc)
    except GarminPersonalApiError as exc:
        if exc.status_code in {401, 403}:
            raise
        pulled["partial"] = True
        pulled["warnings"] = list(dict.fromkeys([*pulled["warnings"], "upstream_unavailable"]))
        pulled["retryAfterSeconds"] = 60

    checkpoint["completed"] = sorted(completed)
    pulled["progress"] = {
        "completedTasks": len(completed),
        "activityPages": (checkpoint["activityOffset"] + 19) // 20,
        "coreComplete": bool(checkpoint.get("coreComplete")),
        "weatherRemaining": pulled.get("weatherRemaining"),
    }
    return pulled


def default_lookback(has_existing: bool, today: date | None = None) -> tuple[date, date]:
    end = today or date.today()
    days = SYNC["activityLookbackDays"] if has_existing else SYNC["initialLookbackDays"]
    return end - timedelta(days=days), end
