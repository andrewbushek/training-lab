from fastapi.testclient import TestClient

from app.main import create_app
from app.services import views
from app.services import forecast as forecast_service
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from app.store.memory import demo_store


def test_races_persist_and_primary_drives_plan(tmp_path, monkeypatch):
    store = demo_store(tmp_path / "overlay.json")
    client = TestClient(create_app(store))
    races = [
        {"id": "ten-k", "name": "Spring 10K", "date": "2027-04-01", "distanceKm": 10, "goalSeconds": 2400},
        {"id": "marathon", "name": "Fall Marathon", "date": "2027-10-01", "distanceKm": 42.195, "goalSeconds": 10800},
    ]
    saved = client.put("/api/settings", json={"races": races, "primaryRaceId": "ten-k"})
    assert saved.status_code == 200
    assert saved.json()["athlete"]["primaryRaceId"] == "ten-k"
    monkeypatch.setattr(views, "forecast", lambda location, day, sleep: {"status": "not-configured", "message": "fallback"})
    plan = client.get("/api/plan").json()
    assert plan["primaryRace"]["id"] == "ten-k"
    assert "Spring 10K" in plan["goalLine"]
    assert plan["scorecard"]["method"] == "deterministic-v1-available-components"
    assert plan["scorecard"]["goalProgress"] is None


def test_primary_race_must_exist(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    response = client.put("/api/settings", json={"races": [], "primaryRaceId": "missing"})
    assert response.status_code == 400


def test_forecast_location_is_explicit_and_bounded(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    response = client.put("/api/settings", json={"forecastLocation": {"label": "Track", "latitude": 91, "longitude": 0}})
    assert response.status_code == 422


def test_forecast_no_daily_maximum_pace_adjustment(monkeypatch):
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: {"daily": {"temperature_2m_max": [35]}})
    forecast_service._CACHE.clear()
    result = forecast_service.forecast({"label": "Track", "latitude": 1, "longitude": 2, "earliestStart": "07:00"}, date.today())
    assert "paceSlowdownPct" not in result
    assert result["status"] == "unavailable"


def test_missing_forecast_never_adjusts_pace():
    result = forecast_service.forecast(None, date(2026, 11, 7))
    assert result["status"] == "not-configured"
    assert "paceSlowdownPct" not in result


def test_recent_location_requires_opt_in_and_expires():
    today = date.today()
    rows = [{"date": today.isoformat(), "startLat": 0, "startLon": 0}]
    assert forecast_service.planning_location({}, rows, today) is None
    result = forecast_service.planning_location({"forecastLocationMode": "recent-activity"}, rows, today)
    assert result["latitude"] == 0
    assert result["source"] == "recent-activity"
    from datetime import timedelta
    assert "unavailable" in forecast_service.planning_location({"forecastLocationMode": "recent-activity"}, rows, today + timedelta(days=8))


def test_hourly_windows_are_local_bounded_and_cached(monkeypatch):
    from datetime import timedelta
    day = date.today() + timedelta(days=1)
    calls = []
    def fetch(*args):
        calls.append(args)
        return {"timezone": "America/New_York", "utc_offset_seconds": -18000, "hourly": {
            "time": [datetime.combine(day, datetime.min.time()).replace(hour=hour, tzinfo=ZoneInfo("America/New_York")).timestamp() for hour in [6, 9, 15]],
            "temperature_2m": [20, 15, 12], "apparent_temperature": [22, 15, 12],
            "precipitation_probability": [20, 10, 0], "wind_speed_10m": [10, 5, 2],
            "weather_code": [0, 0, 0], "is_day": [0, 1, 1]}}
    monkeypatch.setattr(forecast_service, "_fetch", fetch)
    forecast_service._CACHE.clear()
    location = {"label": "Trip", "latitude": 1, "longitude": 2, "window": "morning", "earliestStart": "07:00"}
    result = forecast_service.forecast(location, day)
    assert result["timezone"] == "America/New_York"
    assert result["days"][0]["suggestedWindows"][0]["startLocal"][11:16] == "09:00"
    assert all(row["startLocal"][11:13] != "15" for row in result["days"][0]["suggestedWindows"])
    location["window"] = "all-day"
    assert forecast_service.forecast(location, day)["days"][0]["suggestedWindows"][0]["startLocal"][11:16] == "15:00"
    assert len(calls) == 1


def test_storm_or_missing_hourly_data_not_recommended(monkeypatch):
    from datetime import timedelta
    day = date.today() + timedelta(days=1)
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: {"timezone": "UTC", "hourly": {
        "time": [datetime.combine(day, datetime.min.time()).replace(hour=9, tzinfo=timezone.utc).timestamp()], "temperature_2m": [15], "apparent_temperature": [15],
        "precipitation_probability": [10], "wind_speed_10m": [10], "weather_code": [95], "is_day": [1]}})
    forecast_service._CACHE.clear()
    result = forecast_service.forecast({"label": "Track", "latitude": 1, "longitude": 2, "earliestStart": "07:00"}, day)
    assert result["status"] == "unavailable"
    assert result["days"][0]["suggestedWindows"] == []


def test_forecast_preferences_validate_and_persist(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    assert client.put("/api/settings", json={"forecastWindow": "night"}).status_code == 422
    result = client.put("/api/settings", json={"forecastWindow": "all-day", "forecastLocationMode": "recent-activity"})
    assert result.status_code == 200
    assert result.json()["athlete"]["forecastWindow"] == "all-day"


def test_dst_offsets_and_elapsed_hours(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 1, 13, 30, tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(forecast_service, "datetime", Clock)
    # New York is now EST (UTC-5). 08:00 is elapsed; 09:00 is future.
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: {"timezone": "America/New_York", "hourly": {
        "time": [datetime(2026, 11, 1, hour, tzinfo=timezone.utc).timestamp() for hour in [13, 14]],
        "temperature_2m": [12, 12], "apparent_temperature": [12, 12],
        "precipitation_probability": [0, 0], "wind_speed_10m": [5, 5], "weather_code": [0, 0], "is_day": [1, 1]}})
    forecast_service._CACHE.clear()
    result = forecast_service.forecast({"label": "Track", "latitude": 1, "longitude": 2, "earliestStart": "07:00"}, date(2026, 11, 1))
    windows = result["days"][0]["suggestedWindows"]
    assert len(windows) == 1
    assert windows[0]["startLocal"] == "2026-11-01T09:00-05:00"
    assert windows[0]["endLocal"] == "2026-11-01T10:00-05:00"


def test_forecast_failure_is_cached_without_repeated_network(monkeypatch):
    calls = []
    def fail(*args):
        calls.append(args)
        raise forecast_service.httpx.ConnectError("offline")
    monkeypatch.setattr(forecast_service, "_fetch", fail)
    forecast_service._CACHE.clear()
    location = {"label": "Track", "latitude": 1, "longitude": 2, "earliestStart": "07:00"}
    assert forecast_service.forecast(location, date.today())["status"] == "unavailable"
    assert forecast_service.forecast(location, date.today())["status"] == "unavailable"
    assert len(calls) == 1


def test_coach_forecast_strips_location_labels_and_coordinates(tmp_path, monkeypatch):
    from app.services import coach
    store = demo_store(tmp_path / "overlay.json")
    snapshot = store.snapshot()
    snapshot.athlete["forecastLocationMode"] = "explicit"
    snapshot.athlete["forecastLocation"] = {"label": "PRIVATE ADDRESS", "latitude": 12, "longitude": 34}
    days = [{"date": str(date(2026, 11, 8) + timedelta(days=i)), "suggestedWindows": []} for i in range(9)]
    monkeypatch.setattr(forecast_service, "forecast", lambda *args: {
        "status": "available", "timezone": "UTC", "window": "morning", "rankingBasis": "Heuristic", "retrievedAt": "2026-11-07T00:00:00Z", "days": days})
    context = coach.build_context(snapshot)
    assert context["forecastPlanning"]["days"] == days[:7]
    assert "PRIVATE ADDRESS" not in str(context)
    assert "latitude" not in str(context)


def test_primary_race_without_target_is_valid(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    race = {"id": "untimed", "name": "Example race", "date": "2027-04-01", "distanceKm": 10, "goalSeconds": None}
    saved = client.put("/api/settings", json={"races": [race], "primaryRaceId": "untimed"})
    assert saved.status_code == 200
    plan = client.get("/api/plan")
    assert plan.status_code == 200
    assert plan.json()["primaryRace"]["goalSeconds"] is None


def test_training_availability_never_guesses_wake_time():
    day = date(2026, 11, 8)
    assert forecast_service.training_availability({}, [], day, ZoneInfo("UTC"))[0] is None
    assert forecast_service.training_availability({"earliestStart": "09:30"}, [], day, ZoneInfo("UTC"))[0] == 570
    rows = [{"date": f"2026-11-{d:02d}", "sleepEndUtc": f"2026-11-{d:02d}T16:00:00Z"} for d in (6, 7, 8)]
    # 08:00 Pacific, plus a disclosed 45-minute buffer; never 06:00.
    assert forecast_service.training_availability({}, rows, day, ZoneInfo("America/Los_Angeles"))[0] == 525
    assert forecast_service.training_availability({"earliestStart": "10:00"}, rows, day, ZoneInfo("America/Los_Angeles"))[0] == 600
    assert forecast_service.training_availability({}, rows[:2], day, ZoneInfo("America/Los_Angeles"))[0] is None
    assert forecast_service.training_availability({}, rows, day + timedelta(days=10), ZoneInfo("America/Los_Angeles"))[0] is None


def test_earliest_training_time_validation(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    assert client.put("/api/settings", json={"forecastEarliestStart": "25:00"}).status_code == 422
    saved = client.put("/api/settings", json={"forecastEarliestStart": "09:30"})
    assert saved.status_code == 200
    assert saved.json()["athlete"]["forecastEarliestStart"] == "09:30"


def test_sleep_availability_deduplicates_and_rejects_bad_timing():
    day = date(2026, 11, 8)
    row = {"date": "2026-11-08", "sleepEndUtc": "2026-11-08T16:00:00Z"}
    assert forecast_service.training_availability({}, [row] * 3, day, ZoneInfo("America/Los_Angeles"))[0] is None
    rows = [{"date": f"2026-11-{d:02d}", "sleepEndUtc": f"2026-11-{d:02d}T08:00:00"} for d in (6, 7, 8)]
    assert forecast_service.training_availability({}, rows, day, ZoneInfo("UTC"))[0] is None
    rows = [{"date": f"2026-11-{d:02d}", "sleepEndUtc": "2020-01-01T08:00:00Z"} for d in (6, 7, 8)]
    assert forecast_service.training_availability({}, rows, day, ZoneInfo("UTC"))[0] is None


def test_sleep_availability_handles_dst_and_irregular_schedule():
    day = date(2026, 11, 2)
    rows = [
        {"date": "2026-10-31", "sleepEndUtc": "2026-10-31T15:00:00Z"},
        {"date": "2026-11-01", "sleepEndUtc": "2026-11-01T16:00:00Z"},
        {"date": "2026-11-02", "sleepEndUtc": "2026-11-02T16:00:00Z"},
    ]
    assert forecast_service.training_availability({}, rows, day, ZoneInfo("America/Los_Angeles"))[0] == 525
    rows[-1]["sleepEndUtc"] = "2026-11-03T02:00:00Z"  # 18:00 local, irregular timing.
    assert forecast_service.training_availability({}, rows, day, ZoneInfo("America/Los_Angeles"))[0] is None
    assert forecast_service.training_availability({"earliestStart": "10:00"}, rows, day, ZoneInfo("America/Los_Angeles"))[0] == 600


def test_forecast_needs_availability_and_filters_early_hours(monkeypatch):
    day = datetime.now(timezone.utc).date() + timedelta(days=1)
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: {"timezone": "UTC", "hourly": {
        "time": [datetime.combine(day, datetime.min.time()).replace(hour=h, tzinfo=timezone.utc).timestamp() for h in (6, 9, 10)],
        "temperature_2m": [12] * 3, "apparent_temperature": [12] * 3,
        "precipitation_probability": [0] * 3, "wind_speed_10m": [2] * 3,
        "weather_code": [0] * 3, "is_day": [1] * 3}})
    forecast_service._CACHE.clear()
    location = {"label": "Track", "latitude": 1, "longitude": 2}
    assert forecast_service.forecast(location, day)["status"] == "availability-needed"
    rows = [{"date": str(day - timedelta(days=i)), "sleepEndUtc": f"{day - timedelta(days=i)}T08:30:00Z"} for i in (1, 2, 3)]
    result = forecast_service.forecast(location, day, rows)
    assert result["earliestStart"] == "09:15"
    assert [w["startLocal"][11:16] for w in result["days"][0]["suggestedWindows"]] == ["10:00"]


def test_sleep_mapper_keeps_absolute_instants_only():
    from app.garmin.map import map_sleep_record
    end = datetime(2026, 11, 8, 16, tzinfo=timezone.utc)
    row = map_sleep_record({"calendarDate": "2026-11-08", "sleepEndTimestampGMT": int(end.timestamp() * 1000)})
    assert row["sleepEndUtc"] == "2026-11-08T16:00:00Z"
    assert "sleepStartUtc" not in row
    row = map_sleep_record({"calendarDate": "2026-11-08", "sleepEndTimestampLocal": int(end.timestamp() * 1000)})
    assert "sleepEndUtc" not in row
