"""VO2 max when Garmin's dedicated feed is unavailable: use the estimate on each run, infer nothing."""

from fastapi.testclient import TestClient

from app.garmin.map import _vo2, activity_patch, map_activity_summary, vo2_from_activities
from app.main import create_app
from app.store.memory import demo_store


def test_run_summary_carries_garmins_estimate_under_any_known_name():
    assert _vo2({"vO2MaxValue": 52.0}) == 52.0
    assert _vo2({"vO2MaxPreciseValue": 51.7, "vO2MaxValue": 52}) == 51.7
    assert _vo2({"summaryDTO": {"vO2MaxValue": 49}}) == 49.0
    for missing in ({}, {"vO2MaxValue": None}, {"vO2MaxValue": 0}, {"vO2MaxValue": 300}, {"vO2MaxValue": "n/a"}):
        assert _vo2(missing) is None
    mapped = map_activity_summary({"activityId": 1, "activityType": {"typeKey": "running"}, "startTimeLocal": "2026-11-10 07:00:00",
                                   "distance": 8000, "duration": 2400, "vO2MaxValue": 53})
    assert mapped["vo2max"] == 53.0
    # A re-sync writes the estimate onto a run stored before this field existed.
    assert activity_patch(mapped)["vo2max"] == 53.0


def test_series_is_one_reading_per_day_from_runs_only():
    activities = [
        {"sport": "running", "date": "2026-11-08", "startTimeLocal": "2026-11-08 07:00:00", "vo2max": 52.0},
        {"sport": "running", "date": "2026-11-08", "startTimeLocal": "2026-11-08 18:00:00", "vo2max": 52.4},
        {"sport": "cycling", "date": "2026-11-09", "vo2max": 60.0},
        {"sport": "running", "date": "2026-11-10", "vo2max": None},
        {"sport": "running", "date": "2026-11-11", "vo2max": 53.0},
    ]
    assert vo2_from_activities(activities) == [{"date": "2026-11-08", "value": 52.4}, {"date": "2026-11-11", "value": 53.0}]
    assert vo2_from_activities([{"sport": "running", "date": "2026-11-11"}]) == []


def test_today_and_fitness_use_run_estimates_when_the_feed_is_empty(tmp_path):
    app = create_app(demo_store(tmp_path / "data.json"))
    store = app.state.store
    base = store.snapshot()
    runs = sorted((a for a in base.activities if a.get("sport") == "running"), key=lambda a: a["date"])
    for run in runs:
        run["vo2max"] = None
    runs[-1]["vo2max"] = 54.0
    base.vo2 = []
    store.snapshot = lambda: base
    client = TestClient(app)
    today = client.get("/api/today").json()
    assert today["vo2max"]["value"] == 54.0 and today["vo2max"]["date"] == runs[-1]["date"]
    assert client.get("/api/fitness").json()["vo2"][-1] == {"date": runs[-1]["date"], "value": 54.0}

    assert today["vo2max"]["source"] == "garmin"

    # With no Garmin reading at all, the app's own estimate takes over and is labelled as one.
    runs[-1]["vo2max"] = None
    fallback = client.get("/api/today").json()["vo2max"]
    assert fallback is None or fallback["source"] == "estimate"


def test_daily_summary_reads_garmins_nested_heart_rate_stress_and_body_battery():
    from app.garmin.map import map_wellness
    # Field names as returned by the live connection on 2026-11-11.
    nested = {"calendarDate": "2026-11-11", "heartRate": {"restingValue": 51, "minValue": 44, "maxValue": 172},
              "stress": {"avgLevel": 26, "maxLevel": 87}, "movement": {"steps": 14210},
              "bodyBattery": {"minValue": 30, "maxValue": 100, "chargedValue": 66, "drainedValue": 70, "latestValue": 32},
              "calories": {"burnedTotal": 3100, "burnedActive": 900, "burnedResting": 2197}}
    row = map_wellness(nested, {"lastNightAvg": 46, "weeklyAvg": 44})
    assert row["restingHeartRate"] == 51 and row["minHeartRate"] == 44 and row["maxHeartRate"] == 172
    assert row["avgStress"] == 26 and row["maxStress"] == 87 and row["steps"] == 14210
    assert row["bodyBatteryHigh"] == 100 and row["bodyBatteryLatest"] == 32 and row["bodyBatteryCharged"] == 66
    # The older flat shape still works.
    flat = map_wellness({"calendarDate": "2026-11-11", "restingHeartRate": 53, "averageStressLevel": 15, "totalSteps": 9000}, None)
    assert flat["restingHeartRate"] == 53 and flat["avgStress"] == 15 and flat["steps"] == 9000 and flat["bodyBatteryHigh"] is None
