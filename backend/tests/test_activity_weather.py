"""Synthetic GPS, absolute-time weather and non-destructive backfills."""
from copy import deepcopy
from datetime import date, datetime, timezone
import time
import httpx
import pytest
from app.garmin.client import BearerToken, GarminPersonalApiError, PersonalApiClient, SyncBudget
from app.garmin.map import WEATHER_VERSION, activity_start_utc, map_activity_summary
from app.garmin.sync import pull_window
from app.garmin.weather import attach_weather, weather_input, weather_is_current
from app.services.views import _with_adjustment
from app.domain.weather import weather_sentence
from app.store.memory import file_live_store

NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)

def raw(identifier=1, **values):
    return {"activityId": identifier, "activityTypeKey": "running", "distance": 10000, "duration": 3000, "averageSpeed": 3.3,
            "startTimeLocal": "2026-10-30 19:37:00", "startTimeGMT": "2026-10-31 02:37:00", "startLatitude": 47.61, "startLongitude": -122.33, **values}

def hour(iso):
    return int(datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp())

def response_for(stamp="2026-10-31T02:00:00Z", temp=25):
    return {"hourly": {"time": [hour(stamp)], "temperature_2m": [temp], "relative_humidity_2m": [70], "wind_speed_10m": [12], "precipitation": [0]}}

def api_for(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = PersonalApiClient(http, budget=SyncBudget(interval=0))
    client.use_token(BearerToken("synthetic-token", time.time() + 86400))
    return client, http

@pytest.mark.parametrize("values,expected", [
    ({"startTimeGMT": "2026-11-01 08:30:00", "startTimeLocal": "2026-11-01 01:30:00"}, "2026-11-01T08:30:00Z"),
    ({"startTimeGMT": "2026-11-01 09:30:00", "startTimeLocal": "2026-11-01 01:30:00"}, "2026-11-01T09:30:00Z"),
    ({"startTimeLocal": "2026-11-01T01:30:00-07:00"}, "2026-11-01T08:30:00Z"),
    ({"startTimeLocal": "2026-11-01T01:30:00-08:00"}, "2026-11-01T09:30:00Z"),
    ({"startTimeLocal": "2026-03-08 02:30:00"}, None), ({"startTimeLocal": "2026-11-01 01:30:00"}, None),
    ({"startTimeLocal": "2026-11-01"}, None),
    ({"startTimeGMT": "bad", "beginTimestamp": hour("2026-11-01T06:10:00Z") * 1000}, "2026-11-01T06:10:00Z"),
    ({"startTimeGMT": "2026-10-31T10:00:00+05:30"}, "2026-10-31T04:30:00Z"), ({"beginTimestamp": float('nan')}, None),
])
def test_absolute_start_not_home_timezone(values, expected):
    assert activity_start_utc(values) == expected

def test_mapper_keeps_zero_coordinates_and_absolute_start():
    item = map_activity_summary(raw(startLatitude=0, startLongitude=0))
    assert item["startedAtUtc"] == "2026-10-31T02:37:00Z" and item["date"] == "2026-10-30"
    assert item["startLat"] == item["startLon"] == 0 and weather_input(item)[1] is None

def test_utc_date_and_matching_hour_not_eight_am_or_local_date():
    def handler(request):
        assert "authorization" not in request.headers
        assert request.url.host == "archive-api.open-meteo.com"
        assert request.url.params["start_date"] == "2026-10-31"
        assert request.url.params["timezone"] == "UTC" and request.url.params["timeformat"] == "unixtime"
        assert request.url.params["latitude"] == "47.61"
        data = response_for()
        data["hourly"]["time"].append(hour("2026-10-31T08:00:00Z")); data["hourly"]["temperature_2m"].append(5)
        return httpx.Response(200, json=data)
    item = map_activity_summary(raw()); api, http = api_for(handler)
    try:
        attach_weather(api, item, NOW)
        assert item["tempC"] == 25 and item["weather"]["sampledAtUtc"] == "2026-10-31T02:00:00Z"
        assert item["weather"]["product"] == "historical-model" and weather_is_current(item)
        assert item["adjPacePerKmSeconds"] < item["pacePerKmSeconds"]
    finally: http.close()

def test_recent_run_uses_recent_past_model_not_delayed_archive():
    def handler(request):
        assert request.url.host == "api.open-meteo.com"
        return httpx.Response(200, json=response_for("2026-11-07T06:00:00Z"))
    item = map_activity_summary(raw(startTimeGMT="2026-11-07 06:20:00")); api, http = api_for(handler)
    try:
        attach_weather(api, item, NOW)
        assert item["weather"]["product"] == "recent-model"
    finally: http.close()

@pytest.mark.parametrize("changes,status", [({"startLat": None}, "missing-location"), ({"startLat": float('nan')}, "missing-location"), ({"startLon": 181}, "missing-location"), ({"startedAtUtc": None}, "missing-time"), ({"startedAtUtc": "2026-11-01T01:30:00"}, "missing-time"), ({"startedAtUtc": "2026-12-01T06:00:00Z"}, "future-start")])
def test_missing_ambiguous_inputs_never_guess_or_call_provider(changes, status):
    item = {**map_activity_summary(raw()), **changes}; api, http = api_for(lambda _: pytest.fail("Must not call provider"))
    try:
        attach_weather(api, item, NOW)
        assert item["weatherLookup"]["status"] == status and item["tempC"] is None
    finally: http.close()

@pytest.mark.parametrize("body", [response_for("2026-10-31T08:00:00Z"), {"hourly": {"time": [hour("2026-10-31T02:00:00Z")], "temperature_2m": []}}])
def test_wrong_or_missing_hour_preserves_cache_without_claiming_match(body):
    item = {**map_activity_summary(raw()), "tempC": 31, "humidityPct": 81, "adjPacePerKmSeconds": 260}
    api, http = api_for(lambda _: httpx.Response(200, json=body))
    try:
        with pytest.raises(GarminPersonalApiError): attach_weather(api, item, NOW)
        assert item["tempC"] == 31 and item["humidityPct"] == 81
        shown = _with_adjustment(item)
        assert shown["tempC"] is None and shown["adjPacePerKmSeconds"] is None
        assert "unavailable" in weather_sentence(300, None, None, None, lookup=shown["weatherLookup"])
    finally: http.close()

def test_success_preserves_previous_value_and_clears_missing_old_fields(tmp_path):
    store = file_live_store(tmp_path / "weather.json")
    item = {**map_activity_summary(raw()), "tempC": 31, "humidityPct": 81, "dewPointC": 20, "splits": [{"km": 1}]}
    pulled = {"activities": [item], "sleep": [], "wellness": [], "vo2": [], "predictions": []}
    store.merge_pull(pulled, {})
    data = response_for(temp=10); data["hourly"]["relative_humidity_2m"] = [None]
    api, http = api_for(lambda _: httpx.Response(200, json=data))
    try:
        attach_weather(api, item, NOW); store.merge_pull(pulled, {})
        saved = store.snapshot().activities[0]
        assert saved["tempC"] == 10 and saved["humidityPct"] is None and saved["dewPointC"] is None
        assert saved["previousWeather"]["tempC"] == 31 and saved["splits"] == [{"km": 1}]
        assert saved["weather"]["version"] == WEATHER_VERSION and weather_is_current(saved)
    finally: http.close()

def test_changed_location_invalidates_enrichment_without_deleting_cache():
    item = map_activity_summary(raw()); api, http = api_for(lambda _: httpx.Response(200, json=response_for()))
    try:
        attach_weather(api, item, NOW)
        changed = {**item, "startLat": 51.5, "startLon": -0.1}
        assert _with_adjustment(changed)["tempC"] is None and changed["tempC"] == 25
    finally: http.close()

def test_backfill_advances_beyond_newest_three_preserving_metrics():
    calls = []
    def handler(request):
        if request.url.host in ("api.open-meteo.com", "archive-api.open-meteo.com"):
            calls.append(str(request.url)); return httpx.Response(200, json=response_for())
        if "/activities/search/" in request.url.path: return httpx.Response(200, json=[raw(i) for i in range(1, 6)])
        return httpx.Response(200, json=[])
    api, http = api_for(handler)
    try:
        first = pull_window(api, date(2026, 10, 30), date(2026, 10, 31))
        assert first["partial"] and "weather_backfill" in first["warnings"]
        assert first["progress"]["weatherRemaining"] == 2 and len(calls) == 3
        preserved = deepcopy(first["activities"]); api2, http2 = api_for(handler)
        try:
            second = pull_window(api2, date(2026, 10, 30), date(2026, 10, 31), resume=first["checkpoint"], existing_activities=preserved)
            assert not second["partial"]
            merged = {row["id"]: row for row in preserved}; merged.update({row["id"]: row for row in second["activities"]})
            assert len(calls) == 5 and all(weather_is_current(row) for row in merged.values())
            assert all(row["distanceMeters"] == 10000 for row in merged.values())
        finally: http2.close()
    finally: http.close()


def test_coach_omits_legacy_adjustment_and_receives_only_matched_weather(tmp_path):
    from app.services.coach import build_context
    from app.store.memory import demo_store
    snapshot = demo_store(tmp_path / "overlay.json").snapshot()
    snapshot.as_of = "2026-10-31"
    snapshot.activities = [{**map_activity_summary(raw()), "tempC": 31, "adjPacePerKmSeconds": 260}]
    assert "adjPacePerKmSeconds" not in build_context(snapshot)["recentActivities"][0]
    api, http = api_for(lambda _: httpx.Response(200, json=response_for()))
    try:
        attach_weather(api, snapshot.activities[0], NOW)
        context = build_context(snapshot)
        assert context["recentActivities"][0]["runWeather"]["tempC"] == 25
        assert "startLat" not in str(context) and "startLon" not in str(context)
    finally: http.close()
