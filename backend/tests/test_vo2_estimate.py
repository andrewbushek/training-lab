"""The app's own VO2 max estimate and the race times derived from it."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.domain import vo2
from app.main import create_app
from app.store.memory import demo_store

AS_OF = date(2026, 11, 11)


def run(days_ago, pace=314, hr=138, minutes=50, max_hr=176, **extra):
    seconds = minutes * 60
    return {"sport": "running", "date": (AS_OF - timedelta(days=days_ago)).isoformat(), "durationSeconds": seconds,
            "distanceMeters": seconds / pace * 1000, "pacePerKmSeconds": pace, "avgHr": hr, "maxHr": max_hr, **extra}


def wellness(resting=52, days=10):
    return [{"date": (AS_OF - timedelta(days=n)).isoformat(), "restingHeartRate": resting} for n in range(days)]


def test_race_model_matches_published_daniels_values():
    # Daniels' tables: VDOT 50 is about a 3:10:49 marathon and a 19:57 5K; VDOT 60 about 2:43:25.
    assert vo2.race_seconds(50, 42195) == pytest.approx(3 * 3600 + 10 * 60 + 49, abs=45)
    assert vo2.race_seconds(50, 5000) == pytest.approx(19 * 60 + 57, abs=12)
    assert vo2.race_seconds(60, 42195) == pytest.approx(2 * 3600 + 43 * 60 + 25, abs=45)
    times = vo2.predictions(55, "2026-11-11")
    assert times["fiveK"] < times["tenK"] < times["half"] < times["marathon"]
    assert vo2.race_seconds(10, 5000) is None and vo2.predictions(10, "2026-11-11") is None


def test_one_run_reading_follows_the_stated_formula():
    # 8:25/mi (314 s/km) is 191.1 m/min: cost 34.0. HR 138 with rest 52 and max 185 is 64.7% of reserve.
    value = vo2.run_reading(run(0), hr_max=185, hr_rest=52)
    assert value == pytest.approx(3.5 + (vo2.oxygen_cost(60000 / 314) - 3.5) / ((138 - 52) / (185 - 52)), abs=0.01)
    assert 49 < value < 52
    # Heat-adjusted pace is used when the run has matched weather.
    assert vo2.run_reading(run(0, adjPacePerKmSeconds=300), 185, 52) > value


@pytest.mark.parametrize("bad", [
    {"minutes": 12}, {"hr": 105}, {"hr": 184}, {"pace": 700}, {"sport": "cycling"}, {"avgHr": None},
])
def test_runs_that_cannot_give_a_fair_reading_are_left_out(bad):
    fields = {k: v for k, v in bad.items() if k in {"minutes", "hr", "pace"}}
    activity = {**run(0, **fields), **{k: v for k, v in bad.items() if k not in fields}}
    assert vo2.run_reading(activity, 185, 52) is None


def test_estimate_is_the_four_week_median_and_needs_three_runs():
    activities = [run(1, hr=138), run(4, hr=150, pace=280), run(8, hr=142), run(12, hr=200, pace=250), run(20, hr=136)]
    result = vo2.estimate(activities, wellness(), 34, AS_OF)
    assert result["series"] and result["series"][-1]["date"] == (AS_OF - timedelta(days=1)).isoformat()
    assert 45 < result["series"][-1]["value"] < 60
    assert result["basis"]["restingHeartRate"] == 52 and result["basis"]["runsUsed"] >= 3
    two = vo2.estimate(activities[:2], wellness(), 34, AS_OF)
    assert two["series"] == [] and "at least 3" in two["basis"]["missing"]


def test_estimate_refuses_to_guess_without_a_resting_heart_rate():
    result = vo2.estimate([run(n) for n in range(1, 8)], [], 34, AS_OF)
    assert result["series"] == [] and result["basis"]["missing"] == "resting heart rate"


def test_max_heart_rate_ignores_a_single_spike_and_falls_back_to_age():
    activities = [run(n, max_hr=hr) for n, hr in enumerate([178, 181, 176, 209, 180, 179])]
    assert vo2.max_heart_rate(activities, 34, AS_OF)[0] == 181
    assert vo2.max_heart_rate([], 34, AS_OF)[0] == round(208 - 0.7 * 34)
    assert vo2.max_heart_rate([], None, AS_OF)[0] is None


def test_api_labels_the_estimate_and_never_calls_it_garmins(tmp_path):
    app = create_app(demo_store(tmp_path / "data.json"))
    base = app.state.store.snapshot()
    today = date.fromisoformat(base.as_of)
    base.vo2, base.predictions = [], []
    for activity in base.activities:
        activity["vo2max"] = None
    base.activities += [{**run(n), "id": f"est-{n}", "name": "Steady run", "date": (today - timedelta(days=n)).isoformat()} for n in (1, 3, 6, 9)]
    base.wellness += [{"date": (today - timedelta(days=n)).isoformat(), "restingHeartRate": 52} for n in range(5)]
    app.state.store.snapshot = lambda: base
    client = TestClient(app)

    fitness = client.get("/api/fitness").json()
    assert fitness["vo2Source"] == "estimate" and fitness["predictionSource"] == "estimate"
    assert fitness["vo2"] and fitness["vo2Basis"]["runsUsed"] >= 3
    assert fitness["goals"]["predictedSeconds"] == fitness["predictions"][-1]["marathon"]
    assert client.get("/api/today").json()["vo2max"]["source"] == "estimate"

    assert client.put("/api/settings", json={"watchVo2max": 54}).status_code == 200
    assert client.get("/api/fitness").json()["watchVo2max"] == 54
    assert client.put("/api/settings", json={"watchVo2max": 300}).status_code == 422


def test_garmin_values_win_when_they_exist(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "data.json")))
    fitness = client.get("/api/fitness").json()
    assert fitness["vo2Source"] == "garmin" and fitness["predictionSource"] == "garmin" and fitness["vo2Basis"] is None
