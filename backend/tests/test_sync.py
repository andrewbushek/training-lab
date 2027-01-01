"""Bounded/resumable sync using synthetic payloads and deterministic clocks."""

import base64
import json
import gzip
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.garmin.client import TOKEN_URL, BearerToken, PersonalApiClient, SyncBudget, SyncStopped, SyncStopReason, key_fingerprint, retry_after_seconds
from app.garmin.fit import Found
from app.garmin.map import RECORDING_VERSION
from app.garmin.sync import TRIES, empty_pull, pull_window
from app.store.firestore import FirestoreStore, _with_route
from app.store.memory import file_live_store

DAY = date(2026, 11, 6)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for name in ("K_SERVICE", "CLOUD_RUN_JOB", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT", "AUTH_PROXY", "GARMIN_PERSONAL_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("SYNC_REQUEST_INTERVAL_SECONDS", "0")


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def activity(identifier=1, day=DAY):
    return {"activityId": identifier, "startTimeLocal": day.isoformat(), "activityTypeKey": "running", "distance": 10000, "duration": 3000, "averageSpeed": 3.3, "averageHR": 145}


def default_response(request):
    path = request.url.path
    if "/activities/search/" in path:
        return httpx.Response(200, json=[activity()])
    if "dailySleepSummariesByDate" in path:
        return httpx.Response(200, json=[{"calendarDate": str(DAY), "totalSleepSeconds": 27000}])
    if "dailysummaries" in path:
        return httpx.Response(200, json=[{"calendarDate": str(DAY), "restingHeartRate": 45}])
    if "/hrv/daily/" in path:
        return httpx.Response(200, json=[{"calendarDate": str(DAY), "lastNightAvg": 64}])
    return httpx.Response(200, json=[])


def api_for(handler=default_response, **limits):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    api = PersonalApiClient(http, budget=SyncBudget(interval=0, **limits))
    api.use_token(BearerToken("synthetic-bearer", time.time() + 86400))
    return api, http


def test_request_pacing_budget_and_default_production_limits(monkeypatch):
    clock = Clock()
    budget = SyncBudget(interval=1, max_requests=2, deadline=480, clock=clock.clock, sleep=clock.sleep)
    assert budget.before_request() == 30
    assert budget.before_request() == 30
    assert clock.sleeps == [1]
    with pytest.raises(SyncStopped) as stopped:
        budget.before_request()
    assert stopped.value.reason is SyncStopReason.REQUEST_BUDGET
    assert budget.count == 2
    monkeypatch.delenv("SYNC_REQUEST_INTERVAL_SECONDS")
    monkeypatch.setenv("K_SERVICE", "synthetic-service")
    defaults = SyncBudget()
    assert (defaults.interval, defaults.max_requests, defaults.duration) == (1, 80, 480)


def test_deadline_does_not_sleep_or_start_a_request_past_limit():
    clock = Clock()
    budget = SyncBudget(interval=1, max_requests=80, deadline=1, clock=clock.clock, sleep=clock.sleep)
    budget.before_request()
    with pytest.raises(SyncStopped) as stopped:
        budget.before_request()
    assert stopped.value.reason is SyncStopReason.DEADLINE
    assert budget.count == 1
    assert not clock.sleeps


@pytest.mark.parametrize("header,expected", [("120", 120), ("1", 60), ("junk-private-token", 900), ("nan", 900), ("-1", 900)])
def test_retry_after_is_sanitized(header, expected):
    assert retry_after_seconds(header) == expected


def test_retry_after_http_date():
    now = datetime(2026, 11, 6, tzinfo=timezone.utc)
    assert retry_after_seconds(format_datetime(now + timedelta(minutes=5), usegmt=True), now) == 300


def test_rate_limit_circuit_stops_optional_calls_without_retry(caplog):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(429, headers={"Retry-After": "120"}, text="private-health Authorization Bearer synthetic-secret")

    api, http = api_for(handler)
    try:
        with caplog.at_level(logging.INFO):
            for _ in range(2):
                with pytest.raises(SyncStopped) as stopped:
                    api.get_optional("/synthetic-optional")
                assert stopped.value.reason is SyncStopReason.RATE_LIMITED
                assert stopped.value.retry_after_seconds == 120
        assert len(calls) == 1
        assert "private-health" not in caplog.text
        assert "synthetic-secret" not in caplog.text
    finally:
        http.close()


@pytest.mark.parametrize("stop_at", ["sleep", "body-battery", "activity-details"])
def test_429_retains_downloaded_rows_and_stops_all_following_requests(stop_at):
    calls = []
    failed = False

    def handler(request):
        nonlocal failed
        assert not failed, "No request may follow a 429 in the same pull"
        path = request.url.path
        calls.append(path)
        matched = (stop_at == "sleep" and "dailySleepSummaries" in path) or (stop_at == "body-battery" and "bodyBattery" in path) or (stop_at == "activity-details" and path.endswith("/details"))
        if matched:
            failed = True
            return httpx.Response(429, headers={"Retry-After": "240"})
        return default_response(request)

    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY, DAY)
        assert failed
        assert pulled["partial"] is True
        assert pulled["warnings"] == ["rate_limited"]
        assert pulled["retryAfterSeconds"] == 240
        assert len(pulled["activities"]) == 1
        if stop_at != "sleep":
            assert len(pulled["sleep"]) == 1
            assert pulled["wellness"][0]["hrv"] == 64
            assert pulled["checkpoint"]["coreComplete"] is True
        assert api.request_count == len(calls)
    finally:
        http.close()


def test_core_first_daily_endpoints_recent_seven_and_only_six_enriched():
    calls = []

    def handler(request):
        path = request.url.path
        calls.append(path)
        if "/activities/search/" in path:
            return httpx.Response(200, json=[activity(identifier) for identifier in range(1, 11)])
        return default_response(request)

    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY - timedelta(days=120), DAY)
        assert pulled["partial"] is False
        # The split endpoint always 404s on this connection, so it is never called;
        # its requests go to detail reads for more activities instead.
        assert not any(path.endswith("/splits") for path in calls)
        details = [path for path in calls if path.endswith("/details")]
        assert len(details) == 6
        assert len(set(details)) == 6 and all(path.startswith("/activity-service/activity/") for path in details)
        assert "/activity-service/activity/1" not in calls
        assert len([path for path in calls if "spo2acclimation" in path]) == 7
        assert len([path for path in calls if "fitnessage/v2" in path]) == 7
        first_detail = min(calls.index(path) for path in details)
        assert all(index < first_detail for index, path in enumerate(calls) if "dailySleepSummaries" in path or "dailysummaries" in path or "/hrv/daily/" in path)
        # A sync that is cut short has the newest sessions before the numbers nobody waits for.
        last_route = max(index for index, path in enumerate(calls) if "/download-service/" in path)
        assert all(index > last_route for index, path in enumerate(calls) if any(name in path for name in ("spo2", "fitnessage", "maxmet", "racepredictions")))
        assert all(row["sport"] == "running" and row["distanceMeters"] == 10000 for row in pulled["activities"])
        assert api.request_count <= 80
    finally:
        http.close()


def recorded(identifier, day=DAY, **more):
    return {"id": str(identifier), "garminId": identifier, "date": day.isoformat(), "sport": "running", "distanceMeters": 10000, "source": "garmin-personal-api", **more}


def test_routes_come_from_the_original_recordings_newest_first(monkeypatch):
    monkeypatch.setattr("app.garmin.sync.route_from", lambda file: Found([(-48.0, -123.5), (-48.001, -123.5)] if file == b"zip" else []))
    asked = []

    def handler(request):
        if "/download-service/files/activity/" in request.url.path:
            asked.append(int(request.url.path.rsplit("/", 1)[1]))
            assert request.headers["Authorization"] == "Bearer synthetic-bearer" and "zip" in request.headers["Accept"]
            return httpx.Response(200, content=b"zip")
        return default_response(request)

    # Activity 1 is new today. The rest are older, and some need nothing.
    older = [recorded(identifier, DAY - timedelta(days=identifier)) for identifier in range(2, 14)]
    older[0]["polyline"], older[1]["recordingRead"], older[2]["distanceMeters"] = [[0, 0], [5, 5]], RECORDING_VERSION, 0
    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY, DAY, existing_activities=older)
    finally:
        http.close()
    assert asked == [1, 5, 6, 7, 8, 9, 10, 11] and not pulled["partial"] and pulled["coreRead"]
    rows = {row["id"]: row for row in pulled["activities"]}
    assert rows["1"]["polyline"] == [[0.0, 0.0], [0.0, -111.3]] and rows["1"]["routeStart"] == [-48.0, -123.5]
    # Garmin's own start point is left alone: weather and forecasts go by it.
    assert "startLat" not in rows["1"]
    assert set(rows) == {"1", "5", "6", "7", "8", "9", "10", "11"} and all(row["recordingRead"] for row in rows.values())


def test_routes_only_take_the_time_that_is_left_and_the_longest_run_of_a_day_goes_first():
    clock, asked = Clock(), []

    def handler(request):
        clock.now += 1.5
        if "/download-service/" in request.url.path:
            asked.append(int(request.url.path.rsplit("/", 1)[1]))
        return default_response(request) if "/download-service/" not in request.url.path else httpx.Response(200, content=b"")

    waiting = [recorded(index, DAY - timedelta(days=1), distanceMeters=meters) for index, meters in ((2, 1100), (3, 10000), (4, 1300))]
    waiting += [recorded(index, DAY - timedelta(days=index)) for index in range(5, 12)]
    for spent, expected in ((0, [1, 3, 4, 2, 5, 6, 7, 8]), (70, [1, 3, 4])):
        clock.now, clock.sleeps = 0.0, []
        asked.clear()
        api, http = api_for(handler, clock=clock.clock, sleep=clock.sleep)
        clock.now += spent
        try:
            pulled = pull_window(api, DAY, DAY, existing_activities=waiting)
        finally:
            http.close()
        assert asked == expected and not pulled["partial"]


@pytest.mark.parametrize("status, asked_for, read, noted_ok", [
    (404, 5, {"1", "2", "3", "4", "5"}, True),  # typed in by hand: nothing to fetch, now or later
    (401, 3, set(), False), (403, 3, set(), False),  # not open to this key: three questions per sync, and the sync goes on
    (500, 5, set(), False),  # try again next time
])
def test_a_recording_that_cannot_be_read_never_stops_the_sync(status, asked_for, read, noted_ok):
    asked = []

    def handler(request):
        if "/download-service/" in request.url.path:
            asked.append(request.url.path)
            return httpx.Response(status)
        return default_response(request)

    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY, DAY, existing_activities=[recorded(index, DAY - timedelta(days=index)) for index in range(2, 6)])
    finally:
        http.close()
    assert len(asked) == asked_for and not pulled["partial"]
    assert {row["id"] for row in pulled["activities"] if row.get("recordingRead")} == read
    assert not any("polyline" in row for row in pulled["activities"])
    assert {note["ok"] for note in pulled["endpointNotes"] if note["name"] == "activity-recording"} == {noted_ok}


@pytest.mark.parametrize("answer, said, again", [
    (lambda: httpx.Response(404), "Garmin answered with error 404.", True),
    (lambda: httpx.Response(403), "Garmin answered with error 403.", True),
    (lambda: httpx.Response(500), "Garmin answered with error 500.", True),
    (lambda: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), "Garmin didn’t answer in time.", True),
    (lambda: httpx.Response(200, content=b""), "Garmin sent an empty file.", True),
    (lambda: httpx.Response(200, content=b"<gpx></gpx>"), "Garmin’s recording of it has no route.", False),
])
@pytest.mark.parametrize("known_to_details", [True, False])
def test_without_a_usable_recording_the_route_comes_from_the_details_or_the_reason_is_kept(answer, said, again, known_to_details):
    """Two surfs had GPS but no map, and nothing in the app said why."""
    points = [{"lat": -48.0, "lon": -123.5}, {"lat": None, "lon": None}, {"lat": -48.001, "lon": -123.5}] if known_to_details else []

    def handler(request):
        if "/download-service/" in request.url.path:
            assert "*/*" in request.headers["Accept"]
            return answer()
        if request.url.path.endswith("/9/details"):
            # Like Garmin, this leaves the route out of a plain question.
            return httpx.Response(200, json={"geoPolylineDTO": {"polyline": points if "maxPolylineSize" in request.url.params else []}})
        return default_response(request)

    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY, DAY, existing_activities=[recorded(9, DAY, sport="other", startLat=-48.0, startLon=-123.5)])
    finally:
        http.close()
    surf = next(row for row in pulled["activities"] if row["id"] == "9")
    assert not pulled["partial"] and surf["recordingTries"] == 1
    if known_to_details:
        assert surf["polyline"] == [[0.0, 0.0], [0.0, -111.3]] and surf["routeStart"] == [-48.0, -123.5] and surf["recordingRead"] == RECORDING_VERSION
    else:
        assert "polyline" not in surf and surf["recordingAnswer"] == said and (surf.get("recordingRead") == RECORDING_VERSION) != again


def test_a_session_says_so_when_garmin_asked_the_app_to_slow_down_and_it_is_next_again():
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "120"}) if "/download-service/" in request.url.path else default_response(request)

    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY, DAY, existing_activities=[recorded(9, DAY, distanceMeters=20000, startLat=-48.0, startLon=-123.5)])
    finally:
        http.close()
    row = next(row for row in pulled["activities"] if row["id"] == "9")
    assert row["recordingAnswer"] == "Garmin asked the app to slow down." and not row.get("recordingTries")
    assert pulled["partial"] and pulled["warnings"] == ["rate_limited"] and not any("activity-recording:9" in task for task in pulled["checkpoint"]["completed"])


def sync_again(handler, pulled, known, reads):
    """The next sync, the way the app does it: with what was saved, and the old sync's list of finished steps."""
    for row in pulled["activities"] if pulled else []:
        known[row["id"]] = {**known.get(row["id"], {}), **row}
    api, http = api_for(handler)
    reads.clear()
    try:
        done = [task for task in (pulled or {"checkpoint": {"completed": []}})["checkpoint"]["completed"] if task.startswith(("activity-", "weather-"))]
        return pull_window(api, DAY, DAY, resume={"completed": done}, existing_activities=list(known.values()))
    finally:
        http.close()


@pytest.mark.parametrize("kind, field, limit", [("/download-service/", "polyline", 8), ("/details", "series", 6)])
def test_an_unanswered_question_is_asked_again_and_never_holds_up_the_rest(monkeypatch, kind, field, limit):
    """One missed answer used to lose a session's map for good."""
    monkeypatch.setattr("app.garmin.sync.route_from", lambda file: Found([(-48.0, -123.5), (-48.001, -123.5)]))
    answers, reads = iter([503, 503, 200]), []
    samples = {"metricDescriptors": [{"key": "directHeartRate", "metricsIndex": 0}], "activityDetailMetrics": [{"metrics": [150]}] * 30}

    def handler(request):
        if kind not in request.url.path:
            return httpx.Response(404) if "/download-service/" in request.url.path or "/details" in request.url.path else default_response(request)
        if "maxPolylineSize" in request.url.params:
            return httpx.Response(404)
        identifier = int(request.url.path.replace("/details", "").rsplit("/", 1)[1])
        reads.append(identifier)
        return httpx.Response(next(answers) if identifier == 99 else 200, json=samples)

    known = {row["id"]: row for row in [recorded(99, startLat=-48.0, startLon=-123.5), *(recorded(index, DAY, startLat=-48.0, startLon=-123.5) for index in range(10, 30))]}
    # What a sync from before this fix left behind: a step marked as finished, without its result.
    pulled = {"activities": [], "checkpoint": {"completed": ["activity-recording:99", "activity-details:99"]}}
    for turn in range(3):
        pulled = sync_again(handler, pulled, known, reads)
        assert 99 in reads and len(reads) == limit and len(set(reads)) == limit
        assert bool(next(row for row in pulled["activities"] if row["id"] == "99").get(field)) == (turn == 2)
    sync_again(handler, pulled, known, reads)
    assert 99 not in reads


def test_the_app_settles_for_no_route_after_ten_tries():
    reads = []

    def handler(request):
        if "/download-service/" in request.url.path:
            reads.append(request.url.path)
            return httpx.Response(404)
        return default_response(request)

    known, pulled, asked = {"99": recorded(99, startLat=-48.0, startLon=-123.5, detailsChecked=True, recordingRead=True)}, None, 0
    for _ in range(13):
        pulled = sync_again(handler, pulled, known, reads)
        asked += len([path for path in reads if path.endswith("/99")])
    assert asked == TRIES and known["99"]["recordingRead"] == RECORDING_VERSION and not known["99"].get("polyline")


def test_page_budget_partial_resumes_at_next_page():
    offsets = []

    def handler(request):
        if "/activities/search/" in request.url.path:
            offset = int(request.url.params["start"])
            offsets.append(offset)
            return httpx.Response(200, json=[activity(index) for index in range(1, 21)] if offset == 0 else [])
        return default_response(request)

    api, http = api_for(handler, max_requests=1)
    first = pull_window(api, DAY, DAY)
    http.close()
    assert first["partial"] and first["warnings"] == ["request_budget"]
    assert len(first["activities"]) == 20
    assert first["checkpoint"]["activityOffset"] == 20
    api, http = api_for(handler)
    try:
        second = pull_window(api, DAY, DAY, resume=first["checkpoint"], existing_activities=first["activities"])
        assert second["partial"] is False
        assert offsets == [0, 20]
    finally:
        http.close()


def live_client(tmp_path, monkeypatch, handler=default_response, **limits):
    store = file_live_store(tmp_path / "live.json")
    store.save_token("synthetic-bearer", time.time() + 86400, key_fingerprint("synthetic-key"))
    api, http = api_for(handler, **limits)
    monkeypatch.setattr(main, "PersonalApiClient", lambda: api)
    monkeypatch.setattr(main, "secret_status", lambda: {"secretConfigured": True})
    monkeypatch.setattr(main, "load_garmin_api_key", lambda: "synthetic-key")
    return TestClient(main.create_app(store)), store, api, http


def test_partial_persists_and_force_cannot_bypass_cooldown(tmp_path, monkeypatch):
    def handler(request):
        if "dailySleepSummaries" in request.url.path:
            return httpx.Response(429, headers={"Retry-After": "300"})
        return default_response(request)

    client, store, api, http = live_client(tmp_path, monkeypatch, handler)
    try:
        response = client.post("/api/sync")
        assert response.status_code == 200
        summary = response.json()
        assert summary["partial"] and summary["finishedAt"] is None
        assert summary["activities"] == 1
        assert summary["warnings"] == ["rate_limited"]
        assert "checkpoint" not in summary
        assert len(store.snapshot().activities) == 1
        count = api.request_count
        again = client.post("/api/sync?force=true")
        assert again.json()["skipped"] is True
        assert again.json()["reason"] == "Garmin cooldown is active."
        assert api.request_count == count
        meta = client.get("/api/meta").json()
        assert meta["lastSync"]["partial"] is True
        assert meta["lastSync"]["retryAfterAt"] == summary["retryAfterAt"]
        assert "checkpoint" not in str(meta)
        assert "no-store" in response.headers["cache-control"]
    finally:
        http.close()


def test_complete_pull_has_six_hour_gate(tmp_path, monkeypatch):
    client, store, api, http = live_client(tmp_path, monkeypatch)
    try:
        result = client.post("/api/sync").json()
        assert result["partial"] is False
        assert result["finishedAt"]
        count = api.request_count
        again = client.post("/api/sync").json()
        assert again["skipped"] and again["partial"] is False
        assert api.request_count == count
        assert store.snapshot().sync["checkpoint"] is None
    finally:
        http.close()


def test_core_5xx_preserves_progress_and_resumes_original_window_without_repeating_success(tmp_path, monkeypatch):
    calls = []

    def failing(request):
        calls.append(request.url.path)
        if "dailysummaries" in request.url.path:
            return httpx.Response(503, text="synthetic-private-upstream-body")
        return default_response(request)

    client, store, api, http = live_client(tmp_path, monkeypatch, failing)
    first = client.post("/api/sync").json()
    http.close()
    assert first["partial"] and first["warnings"] == ["upstream_unavailable"]
    assert len(store.snapshot().sleep) == 1
    assert first["finishedAt"] is None
    state = store.snapshot().sync
    state["retryAfterAt"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    store.merge_pull(empty_pull(date.fromisoformat(first["window"]["start"]), date.fromisoformat(first["window"]["end"])), state)
    resumed_calls = []

    def resumed(request):
        resumed_calls.append(request.url.path)
        return default_response(request)

    next_api, next_http = api_for(resumed)
    monkeypatch.setattr(main, "PersonalApiClient", lambda: next_api)
    try:
        second = client.post("/api/sync").json()
        assert second["partial"] is False
        assert second["window"] == first["window"]
        assert (date.fromisoformat(second["window"]["end"]) - date.fromisoformat(second["window"]["start"])).days == 120
        assert not any("/activities/search/" in path for path in resumed_calls)
        assert len([path for path in resumed_calls if "dailySleepSummaries" in path]) == 4
        assert len(store.snapshot().activities) == 1
        assert second["finishedAt"]
    finally:
        next_http.close()


def test_summary_merge_preserves_enrichment_and_existing_recovery(tmp_path):
    store = file_live_store(tmp_path / "live.json")
    first = empty_pull(DAY, DAY)
    first["activities"] = [{"id": "1", "date": str(DAY), "distanceMeters": 9000, "splits": [{"km": 1}], "series": [{"hr": 150}], "tempC": 22}]
    first["wellness"] = [{"date": str(DAY), "hrv": 65, "restingHeartRate": 45}]
    store.merge_pull(first, {})
    second = empty_pull(DAY, DAY)
    second["activities"] = [{"id": "1", "date": str(DAY), "distanceMeters": 10000, "splits": [], "series": [], "tempC": None}]
    second["wellness"] = [{"date": str(DAY), "hrv": None, "restingHeartRate": 46}]
    store.merge_pull(second, {})
    row = store.snapshot().activities[0]
    assert row["splits"] == [{"km": 1}] and row["series"] == [{"hr": 150}]
    assert row["tempC"] == 22 and row["distanceMeters"] == 10000
    assert store.snapshot().wellness[0] == {"date": str(DAY), "hrv": 65, "restingHeartRate": 46}


def test_the_shown_sync_time_follows_the_training_data_not_the_extras(tmp_path, monkeypatch):
    """Garmin may slow us down while old routes are read. What the athlete sees is current all the same."""
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "120"}) if "/download-service/" in request.url.path else default_response(request)

    client, store, api, http = live_client(tmp_path, monkeypatch, handler)
    try:
        before = datetime.now(timezone.utc).replace(microsecond=0)
        result = client.post("/api/sync?force=true").json()
        assert result["partial"] and result["warnings"] == ["rate_limited"] and result["finishedAt"] is None
        shown = client.get("/api/meta").json()["lastSyncAt"]
        assert datetime.fromisoformat(shown) >= before
    finally:
        http.close()


def test_duplicate_in_process_sync_fails_immediately(tmp_path, monkeypatch):
    client, store, api, http = live_client(tmp_path, monkeypatch)
    entered, release = threading.Event(), threading.Event()

    def blocking(client, start, end, **kwargs):
        entered.set()
        assert release.wait(3)
        return empty_pull(start, end)

    monkeypatch.setattr(main, "pull_window", blocking)
    results = []
    worker = threading.Thread(target=lambda: results.append(client.post("/api/sync")))
    try:
        worker.start()
        assert entered.wait(2)
        second = client.post("/api/sync")
        assert second.status_code == 409
        assert second.json()["detail"] == "A sync is already in progress."
    finally:
        release.set()
        worker.join(4)
        http.close()
    assert results[0].status_code == 200


def test_deadline_after_completed_activity_page_returns_partial_rows():
    clock = Clock()

    def handler(request):
        response = default_response(request)
        clock.now += 1
        return response

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        api = PersonalApiClient(http, budget=SyncBudget(interval=0, deadline=2, clock=clock.clock, sleep=clock.sleep))
        api.use_token(BearerToken("synthetic-token", time.time() + 86400))
        pulled = pull_window(api, DAY, DAY)
    assert pulled["partial"] is True
    assert pulled["warnings"] == ["deadline"]
    assert len(pulled["activities"]) == 1
    assert api.request_count == 2


def test_weather_enrichment_is_bounded_and_keeps_activity_summary_metrics():
    weather_calls = []

    def handler(request):
        if request.url.host in {"archive-api.open-meteo.com", "api.open-meteo.com"}:
            assert "Authorization" not in request.headers
            weather_calls.append(request.url.path)
            return httpx.Response(200, json={"hourly": {"time": [int(datetime(2026, 11, 6, 8, tzinfo=timezone.utc).timestamp())], "temperature_2m": [25], "relative_humidity_2m": [70]}})
        if "/activities/search/" in request.url.path:
            return httpx.Response(200, json=[{**activity(identifier), "startTimeGMT": "2026-11-06 08:15:00", "startLatitude": 40.1, "startLongitude": -90.1} for identifier in range(1, 6)])
        return default_response(request)

    api, http = api_for(handler)
    try:
        pulled = pull_window(api, DAY, DAY)
        assert pulled["partial"] and "weather_backfill" in pulled["warnings"]
        assert len(weather_calls) == 3
        enriched = [row for row in pulled["activities"] if row.get("tempC") is not None]
        assert len(enriched) == 3
        assert all(row["distanceMeters"] == 10000 and row["sport"] == "running" for row in pulled["activities"])
        assert all(row["adjPacePerKmSeconds"] < row["pacePerKmSeconds"] for row in enriched)
    finally:
        http.close()


def test_token_exchange_429_persists_cooldown_without_following_data_calls(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        assert str(request.url) == TOKEN_URL
        return httpx.Response(429, headers={"Retry-After": "600"})

    client, store, api, http = live_client(tmp_path, monkeypatch, handler)
    (tmp_path / "token.json").unlink()
    try:
        response = client.post("/api/sync")
        assert response.status_code == 200
        summary = response.json()
        assert summary["partial"] is True
        assert summary["warnings"] == ["rate_limited"]
        assert summary["activities"] == summary["sleepNights"] == 0
        assert summary["retryAfterAt"]
        assert len(calls) == 1
        assert client.post("/api/sync?force=true").json()["skipped"] is True
        assert len(calls) == 1
    finally:
        http.close()


def test_partial_preserves_last_complete_success_and_does_not_apply_six_hour_gate(tmp_path, monkeypatch):
    client, store, api, http = live_client(tmp_path, monkeypatch, max_requests=1)
    last_success = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    state = empty_pull(DAY, DAY)
    store.merge_pull(state, {"finishedAt": last_success})
    try:
        partial = client.post("/api/sync?force=true").json()
        assert partial["partial"] and partial["finishedAt"] == last_success
        assert store.snapshot().sync["finishedAt"] == last_success
        next_api, next_http = api_for()
        monkeypatch.setattr(main, "PersonalApiClient", lambda: next_api)
        try:
            resumed = client.post("/api/sync").json()
            assert resumed["partial"] is False
            assert not resumed.get("skipped")
            assert resumed["window"] == partial["window"]
        finally:
            next_http.close()
    finally:
        http.close()


def test_refreshed_data_bearer_is_saved_for_future_syncs(tmp_path, monkeypatch, caplog):
    expiration = int(time.time() + 2 * 86400)
    encoded = base64.urlsafe_b64encode(json.dumps({"exp": expiration}).encode()).rstrip(b"=").decode()
    token = f"e30.{encoded}.synthetic-refreshed-bearer"
    exchanges = []

    def handler(request):
        if str(request.url) == TOKEN_URL:
            exchanges.append(True)
            return httpx.Response(200, text=token)
        if "/activities/search/" in request.url.path and request.headers["Authorization"] == "Bearer synthetic-bearer":
            return httpx.Response(401)
        return default_response(request)

    client, store, api, http = live_client(tmp_path, monkeypatch, handler)
    try:
        with caplog.at_level(logging.INFO):
            result = client.post("/api/sync").json()
        assert result["partial"] is False
        assert len(exchanges) == 1
        assert store.read_token()["accessToken"] == token
        assert result["tokenExpiresAt"] == datetime.fromtimestamp(expiration, tz=timezone.utc).isoformat()
        assert token not in caplog.text
    finally:
        http.close()


def test_firestore_uses_merge_without_empty_enrichment_overwrites():
    writes = []
    documents = {("activities", "1"): {"id": "1", "splits": [{"km": 1}], "series": [{"hr": 150}], "tempC": 22}}

    class Ref:
        def __init__(self, collection, identifier):
            self.key = (collection, identifier)

        def set(self, value):
            documents[self.key] = value

    class Collection:
        def __init__(self, name):
            self.name = name

        def document(self, identifier):
            return Ref(self.name, identifier)

    class Batch:
        def set(self, ref, value, *, merge):
            writes.append((value, merge))
            documents[ref.key] = {**documents.get(ref.key, {}), **value}

        def commit(self):
            pass

    class Db:
        def collection(self, name):
            return Collection(name)

        def batch(self):
            return Batch()

    store = FirestoreStore.__new__(FirestoreStore)
    store.db = Db()
    store._cache = None
    store._doc = lambda *args: None
    pulled = empty_pull(DAY, DAY)
    pulled["activities"] = [{"id": "1", "date": str(DAY), "distanceMeters": 10000, "splits": [], "series": [], "tempC": None, "polyline": [[0.0, 0.0], [12.5, -3.0]]}]
    store.merge_pull(pulled, {"partial": True})
    assert writes[0][1] is True
    # Firestore refuses a list inside a list, so the route is stored flat and comes back whole.
    assert "polyline" not in writes[0][0] and writes[0][0]["track"] == [0.0, 0.0, 12.5, -3.0]
    assert _with_route(dict(writes[0][0]))["polyline"] == [[0.0, 0.0], [12.5, -3.0]] and "polyline" not in _with_route({"id": "2"})
    assert documents[("activities", "1")]["splits"] == [{"km": 1}]
    assert documents[("activities", "1")]["tempC"] == 22
    assert documents[("activities", "1")]["distanceMeters"] == 10000


def test_429_does_not_read_or_log_upstream_error_body(caplog):
    class ForbiddenBody(httpx.SyncByteStream):
        def __iter__(self):
            pytest.fail("A 429 error body must never be read")
            yield b""

    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "120"}, stream=ForbiddenBody())

    api, http = api_for(handler)
    try:
        with pytest.raises(SyncStopped):
            api.get("/synthetic")
        assert api.request_count == 1
        assert not caplog.text
    finally:
        http.close()


def test_success_stream_checks_deadline_between_chunks():
    clock = Clock()
    chunks = []

    class SlowBody(httpx.SyncByteStream):
        def __iter__(self):
            for index in range(10):
                clock.now += 0.6
                chunks.append(index)
                yield b" "

    def handler(request):
        return httpx.Response(200, stream=SlowBody())

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        api = PersonalApiClient(http, budget=SyncBudget(interval=0, deadline=1, clock=clock.clock, sleep=clock.sleep))
        api.use_token(BearerToken("synthetic", time.time() + 86400))
        with pytest.raises(SyncStopped) as stopped:
            api.get("/synthetic")
        assert stopped.value.reason is SyncStopReason.DEADLINE
        assert chunks == [0, 1]


def test_streaming_preserves_compressed_json_response_contract():
    def handler(request):
        return httpx.Response(200, headers={"Content-Encoding": "gzip", "Content-Type": "application/json"}, content=gzip.compress(b'{"synthetic": true}'))

    api, http = api_for(handler)
    try:
        assert api.get("/synthetic") == {"synthetic": True}
    finally:
        http.close()


def test_unit_mapping_upgrade_bypasses_six_hour_gate_and_refreshes_full_supported_window(tmp_path, monkeypatch):
    requested_starts = []

    def handler(request):
        if "/activities/search/" in request.url.path:
            requested_starts.append(request.url.params["startDate"])
        return default_response(request)

    client, store, api, http = live_client(tmp_path, monkeypatch, handler)
    today = datetime.now(timezone.utc).date()
    old = empty_pull(today, today)
    old["activities"] = [{"id": "1", "garminId": 1, "date": str(today), "source": "garmin-personal-api", "durationSeconds": 12, "strideLengthM": 114, "splits": [{"km": 1}]}]
    store.merge_pull(old, {"finishedAt": datetime.now(timezone.utc).isoformat()})
    try:
        result = client.post("/api/sync").json()
        assert not result.get("skipped") and result["partial"] is False
        assert requested_starts == [(today - timedelta(days=120)).isoformat()]
        assert result["activityMappingVersion"] == 2
        assert store.snapshot().activities[0]["mappingVersion"] == 2
        assert store.snapshot().activities[0]["durationSeconds"] == 3000
        assert store.snapshot().activities[0]["splits"] == [{"km": 1}]
        assert client.post("/api/sync").json()["skipped"] is True
    finally:
        http.close()


def test_unit_upgrade_never_bypasses_upstream_cooldown(tmp_path, monkeypatch):
    client, store, api, http = live_client(tmp_path, monkeypatch)
    today = datetime.now(timezone.utc).date()
    old = empty_pull(today, today)
    old["activities"] = [{"id": "1", "date": str(today), "source": "garmin-personal-api"}]
    retry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    store.merge_pull(old, {"finishedAt": datetime.now(timezone.utc).isoformat(), "retryAfterAt": retry})
    try:
        result = client.post("/api/sync?force=true").json()
        assert result["skipped"] and result["retryAfterAt"] == retry
        assert api.request_count == 0
    finally:
        http.close()


def test_old_unit_checkpoint_restarts_pages_once_and_then_resumes_new_page_cursor(tmp_path, monkeypatch):
    offsets = []

    def handler(request):
        if "/activities/search/" in request.url.path:
            offset = int(request.url.params["start"])
            offsets.append(offset)
            return httpx.Response(200, json=[activity(index) for index in range(1, 21)] if offset == 0 else [])
        return default_response(request)

    client, store, api, http = live_client(tmp_path, monkeypatch, handler, max_requests=1)
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=120)
    old = empty_pull(start, today)
    old["activities"] = [{"id": "100", "date": str(today), "source": "garmin-personal-api"}]
    store.merge_pull(old, {"partial": True, "finishedAt": None, "window": {"start": str(start), "end": str(today)}, "checkpoint": {"activityOffset": 100, "activitiesDone": True, "completed": []}})
    try:
        first = client.post("/api/sync").json()
        assert first["partial"] and offsets == [0]
        assert store.snapshot().sync["checkpoint"]["mappingVersion"] == 2
        next_api, next_http = api_for(handler)
        monkeypatch.setattr(main, "PersonalApiClient", lambda: next_api)
        try:
            second = client.post("/api/sync").json()
            assert second["partial"] is False
            assert offsets == [0, 20]
            assert second["window"] == first["window"]
            assert client.post("/api/sync").json()["skipped"] is True
        finally:
            next_http.close()
    finally:
        http.close()


@pytest.mark.parametrize("days_old,force", [(1, False), (0, True)])
def test_weather_checkpoint_refreshes_current_core_without_losing_enrichment(tmp_path, monkeypatch, days_old, force):
    today = datetime.now(timezone.utc).date()
    old_end = today - timedelta(days=days_old)
    start = old_end - timedelta(days=2)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if "/activities/search/" in request.url.path:
            return httpx.Response(200, json=[activity(999, today)])
        return httpx.Response(200, json=[])

    client, store, api, http = live_client(tmp_path, monkeypatch, handler)
    checkpoint = {"activityOffset": 20, "activitiesDone": True, "coreComplete": True,
                  "mappingVersion": 2, "weatherMappingVersion": 2,
                  "completed": [f"sleep:{start}:{old_end}", f"daily:{start}:{old_end}",
                                "weather-v2:old", "activity-details:old"]}
    old = empty_pull(start, old_end)
    old["activities"] = [{"id": "old", "date": str(start), "source": "garmin-personal-api", "mappingVersion": 2}]
    store.merge_pull(old, {"partial": True, "window": {"start": str(start), "end": str(old_end)},
                          "checkpoint": checkpoint, "activityMappingVersion": 2, "weatherMappingVersion": 2})
    seen = []
    original_pull = main.pull_window
    def capture(*args, **kwargs):
        seen.append(kwargs["resume"])
        return original_pull(*args, **kwargs)
    monkeypatch.setattr(main, "pull_window", capture)
    try:
        response = client.post("/api/sync" + ("?force=true" if force else ""))
        assert response.status_code == 200
        assert response.json()["window"]["end"] == str(today)
        assert seen[0]["activityOffset"] == 0
        assert seen[0]["completed"] == ["weather-v2:old", "activity-details:old"]
        assert any("/activities/search/" in path for path in calls)
        assert any("dailySleepSummaries" in path for path in calls)
        rows = store.snapshot().activities
        assert any(row["date"] == str(today) for row in rows)
        assert any(row["id"] == "old" for row in rows)
    finally:
        http.close()
