"""Per-kilometre splits worked out from detail samples, at sync time and on read."""

import time

import httpx

from app.domain.splits import splits_from_points, splits_from_series
from app.garmin.client import BearerToken, PersonalApiClient, SyncBudget
from app.garmin.map import map_details_track, splits_from_details
from app.garmin.sync import pull_window
from app.services.views import activity_view, activities_view
from app.store.memory import Snapshot
from datetime import date

DAY = date(2026, 11, 6)
KEYS = ["sumDistance", "sumMovingDuration", "directHeartRate", "directElevation", "directSpeed", "directTimestamp", "sumElapsedDuration"]


def detail_payload(paces=(300.0,) * 10, final_meters=400, pause_after_km=5, pause_seconds=120, step=10.0):
    """Samples every `step` seconds of moving time. A pause adds elapsed time but no distance or moving time."""
    samples = []
    distance = moving = elapsed = 0.0
    start_ms = 1_762_400_000_000
    legs = [(pace, 1000.0) for pace in paces] + [(paces[-1], float(final_meters))]
    for leg_index, (pace, meters) in enumerate(legs):
        covered = 0.0
        while covered < meters - 1e-9:
            run = min(step / pace * 1000, meters - covered)
            covered += run
            distance += run
            seconds = run / 1000 * pace
            moving += seconds
            elapsed += seconds
            elevation = 100 + (distance / 1000) * 2  # a steady climb of 2 m per km
            samples.append([distance, moving, 150 + leg_index, elevation, 1000 / pace, start_ms + elapsed * 1000, elapsed])
        if leg_index + 1 == pause_after_km:
            elapsed += pause_seconds
            samples.append([distance, moving, None, elevation, 0.0, start_ms + elapsed * 1000, elapsed])
    return {
        "metricDescriptors": [{"key": key, "metricsIndex": index} for index, key in enumerate(KEYS)],
        "activityDetailMetrics": [{"metrics": row} for row in samples],
    }


def test_full_samples_give_exact_kilometres_and_a_final_partial():
    paces = (310, 305, 300, 300, 295, 300, 300, 290, 285, 280)
    splits = splits_from_details(detail_payload(paces=paces))
    assert [row["km"] for row in splits] == list(range(1, 12))
    assert [row["distanceMeters"] for row in splits[:10]] == [1000.0] * 10
    # The pause after km 5 is not counted: moving time is used, so km 6 keeps its pace.
    assert [row["pacePerKmSeconds"] for row in splits[:10]] == [float(p) for p in paces]
    final = splits[-1]
    assert final["distanceMeters"] == 400.0
    assert final["pacePerKmSeconds"] == 280.0 and final["durationSeconds"] == 112.0
    assert [row["hr"] for row in splits[:3]] == [150, 151, 152]
    assert all(abs(row["elevationGain"] - 2.0) <= 0.15 for row in splits[:10])
    assert set(splits[0]) == {"km", "distanceMeters", "durationSeconds", "pacePerKmSeconds", "hr", "elevationGain"}


def test_short_tail_under_100_m_is_dropped_and_missing_distance_gives_nothing():
    assert len(splits_from_details(detail_payload(final_meters=60))) == 10
    payload = detail_payload()
    payload["metricDescriptors"] = [row for row in payload["metricDescriptors"] if row["key"] != "sumDistance"]
    assert splits_from_details(payload) == []
    assert splits_from_details(None) == [] and splits_from_points([(0, 0)]) == []


def test_samples_running_backwards_are_ignored():
    points = [(0, 0, 150, None), (500, 150, 150, None), (400, 160, 150, None), (1000, 300, 150, None), (1200, 360, 150, None)]
    rows = splits_from_points(points)
    assert rows[0]["pacePerKmSeconds"] == 300.0 and rows[1]["distanceMeters"] == 200.0


def test_stored_series_gives_estimated_splits_scaled_to_recorded_distance():
    paces = (310, 305, 300, 300, 295, 300, 300, 290, 285, 280)
    payload = detail_payload(paces=paces, pause_seconds=600)
    _, series = map_details_track(payload)  # thinned to 240 points with epoch-millisecond timestamps
    assert len(series) == 240 and series[0]["t"] > 1e11
    recorded = 10400
    splits = splits_from_series(series, recorded)
    assert len(splits) == 11
    assert abs(sum(row["distanceMeters"] for row in splits) - recorded) < 1
    # A ten-minute auto-pause does not turn into a slow kilometre.
    for row, expected in zip(splits[:10], paces):
        assert abs(row["pacePerKmSeconds"] - expected) <= 8, (row, expected)
    assert splits[-1]["distanceMeters"] == 400.0
    assert all(row["hr"] for row in splits)


def test_series_estimate_needs_enough_samples_and_distance():
    assert splits_from_series([{"t": 0, "pace": 300}] * 3, 5000) == []
    assert splits_from_series([{"t": i * 10, "pace": 300, "hr": 150} for i in range(100)], None) == []
    standing = [{"t": i * 10, "pace": None, "hr": 90} for i in range(100)]
    assert splits_from_series(standing, 5000) == []


def snapshot_with(activity):
    return Snapshot({"asOf": DAY.isoformat(), "athlete": {}, "activities": [activity]}, sample=False)


def test_runs_synced_before_splits_get_estimated_splits_on_read():
    _, series = map_details_track(detail_payload())
    run = {"id": "7", "sport": "running", "date": DAY.isoformat(), "name": "Morning run", "distanceMeters": 10400,
           "durationSeconds": 3240, "pacePerKmSeconds": 300, "splits": [], "series": series}
    detail = activity_view(snapshot_with(run), "7")["activity"]
    assert len(detail["splits"]) == 11 and detail["splitsSource"] == "series"
    summary = activities_view(snapshot_with(run))["activities"][0]
    assert len(summary["splitPaces"]) == 11
    # Stored Garmin or sample splits win over an estimate.
    stored = {**run, "splits": [{"km": 1, "pacePerKmSeconds": 301, "distanceMeters": 1000}]}
    assert activity_view(snapshot_with(stored), "7")["activity"]["splits"] == stored["splits"]


def details_handler(calls):
    def handler(request):
        path = request.url.path
        calls.append(path)
        if "/activities/search/" in path:
            return httpx.Response(200, json=[
                {"activityId": 11, "startTimeLocal": f"{DAY}T07:00:00", "activityTypeKey": "running", "distance": 10400, "duration": 3240, "averageSpeed": 3.2},
                {"activityId": 12, "startTimeLocal": f"{DAY}T17:00:00", "activityTypeKey": "strength_training", "distance": 0, "duration": 1800},
            ])
        if path.endswith("/details"):
            return httpx.Response(200, json=detail_payload())
        return httpx.Response(200, json=[])
    return handler


def test_sync_stores_splits_from_detail_samples_and_skips_the_split_endpoint():
    calls = []
    http = httpx.Client(transport=httpx.MockTransport(details_handler(calls)))
    api = PersonalApiClient(http, budget=SyncBudget(interval=0))
    api.use_token(BearerToken("synthetic-bearer", time.time() + 86400))
    try:
        pulled = pull_window(api, DAY, DAY)
    finally:
        http.close()
    assert not any(path.endswith("/splits") for path in calls)
    # The strength session has no distance, so it does not use a detail read.
    assert [path for path in calls if path.endswith("/details")] == ["/activity-service/activity/11/details"]
    run = next(row for row in pulled["activities"] if row["id"] == "11")
    assert run["splitsSource"] == "samples" and len(run["splits"]) == 11 and run["series"] and run["detailsChecked"]


def test_activity_already_checked_is_not_read_again():
    calls = []
    http = httpx.Client(transport=httpx.MockTransport(details_handler(calls)))
    api = PersonalApiClient(http, budget=SyncBudget(interval=0))
    api.use_token(BearerToken("synthetic-bearer", time.time() + 86400))
    existing = [{"id": "11", "garminId": 11, "date": DAY.isoformat(), "sport": "running", "distanceMeters": 10400, "detailsChecked": True}]
    try:
        pull_window(api, DAY, DAY, existing_activities=existing)
    finally:
        http.close()
    assert not any(path.endswith("/details") for path in calls)
