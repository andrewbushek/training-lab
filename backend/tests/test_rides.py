"""Easy bike rides in the week plan, and Coach replies that claim a change but send none."""
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.plan_preferences import PlanPreferences
from app.main import create_app
from app.services import coach
from app.services.views import plan_view
from app.store.memory import demo_store


def _snapshot(tmp_path, as_of="2026-11-08"):
    snapshot = demo_store(tmp_path / "data.json").snapshot()
    snapshot.as_of = as_of
    snapshot.sleep, snapshot.load, snapshot.activities = [], [], []
    return snapshot


def _rides(plan):
    return {row["date"]: [s for s in row["sessions"] if s["sport"] == "cycling"] for row in plan["days"]}


def test_dated_rides_land_after_runs_and_on_open_days_without_moving_runs(tmp_path):
    snapshot = _snapshot(tmp_path)
    base = PlanPreferences(mileageMiles=30, availableDays=["Monday", "Tuesday", "Thursday", "Friday", "Sunday"],
                           fullRestDays=["Saturday"]).model_dump()
    with_rides = {**base, "datedRides": {"2026-11-09": 60, "2026-11-14": 120, "2026-11-30": 60}}
    before = plan_view(snapshot, PlanPreferences.model_validate(base).model_dump(), week_offset=1)
    after = plan_view(snapshot, PlanPreferences.model_validate(with_rides).model_dump(), week_offset=1)
    rides = _rides(after)
    monday, saturday = rides["2026-11-09"], rides["2026-11-14"]
    assert monday[0]["durationMinutes"] == 60 and monday[0]["title"] == "Easy spin"
    assert monday[0]["purpose"].startswith("Ride after the run")
    assert saturday[0]["durationMinutes"] == 120 and saturday[0]["title"] == "Easy endurance ride"
    # The Saturday ride replaces the rest entry, and nothing else gets a ride.
    assert all(s["sport"] != "rest" for s in after["days"][5]["sessions"])
    assert sum(len(v) for v in rides.values()) == 2
    run = lambda plan: [(s["title"], s["distanceMeters"]) for row in plan["days"] for s in row["sessions"] if s["sport"] == "running"]
    assert run(before) == run(after)
    assert after["plannedRunMiles"] == before["plannedRunMiles"]
    assert [r["date"] for r in after["rides"]] == ["2026-11-09", "2026-11-14"]


def test_weekly_ride_days_repeat(tmp_path):
    snapshot = _snapshot(tmp_path)
    preferences = PlanPreferences(rideDays={"Wednesday": 45}).model_dump()
    for offset in (0, 1):
        plan = plan_view(snapshot, preferences, week_offset=offset)
        wednesday = next(row for row in plan["days"] if row["weekday"] == "Wednesday")
        if wednesday["relation"] != "past":
            assert any(s["sport"] == "cycling" and s["durationMinutes"] == 45 for s in wednesday["sessions"])


@pytest.mark.parametrize("bad", [
    {"rideDays": {"Monday": 10}},
    {"rideDays": {"Monday": 400}},
    {"rideDays": {"Saturday": 60}, "fullRestDays": ["Saturday"], "availableDays": ["Monday"]},
    {"datedRides": {"next friday": 60}},
    {"rideDays": {"Monday": 60.5}},
])
def test_bad_rides_are_rejected(bad):
    with pytest.raises(ValidationError):
        PlanPreferences.model_validate(bad)


def test_schedule_editor_save_keeps_rides(tmp_path):
    app = create_app(demo_store(tmp_path / "data.json"))
    app.state.store.update_plan_preferences(PlanPreferences(rideDays={"Wednesday": 45}, datedRides={"2099-01-05": 90}).model_dump())
    saved = TestClient(app).post("/api/plan", json={"mileageMiles": 30, "weekFeel": "normal", "availableDays": ["Monday"], "doubleDays": [], "note": ""})
    assert saved.status_code == 200
    preferences = app.state.store.snapshot().plan_preferences
    assert preferences["rideDays"] == {"Wednesday": 45}
    assert preferences["datedRides"] == {"2099-01-05": 90}


def _coach_client(tmp_path, monkeypatch, answers):
    app = create_app(demo_store(tmp_path / "data.json"))
    monkeypatch.setattr(coach, "enabled", lambda: True)
    monkeypatch.setattr(coach, "service_origin", lambda: "https://example.test")
    calls = []

    async def ask(question, context, origin):
        calls.append(context)
        return {"answer": answers[min(len(calls), len(answers)) - 1], "model": "test"}

    monkeypatch.setattr(coach, "ask", ask)
    return TestClient(app), calls


def test_a_reply_that_claims_a_change_without_one_is_asked_again(tmp_path, monkeypatch):
    client, calls = _coach_client(tmp_path, monkeypatch, [
        json.dumps({"answer": "I've added two rides next week.", "preferences": None, "weekOffset": 1}),
        json.dumps({"answer": "Two easy rides next week.", "preferences": {"datedRides": {"2099-01-05": 60}}, "weekOffset": 1}),
    ])
    reply = client.post("/api/coach", json={"question": "Add some bike rides next week"}).json()
    assert len(calls) == 2
    assert "preferences was null" in calls[1]["previousReplyProblem"]
    assert reply["preferences"]["datedRides"] == {"2099-01-05": 60}
    assert reply["answer"] == "Two easy rides next week."


def test_a_rejected_proposal_is_retried_with_the_reason(tmp_path, monkeypatch):
    client, calls = _coach_client(tmp_path, monkeypatch, [
        json.dumps({"answer": "Rides added.", "preferences": {"rideDays": {"Monday": 5}}}),
        json.dumps({"answer": "Rides added.", "preferences": {"rideDays": {"Monday": 60}}}),
    ])
    reply = client.post("/api/coach", json={"question": "Ride Mondays"}).json()
    assert len(calls) == 2 and "rejected" in calls[1]["previousReplyProblem"]
    assert reply["preferences"]["rideDays"] == {"Monday": 60}


def test_a_plain_answer_is_not_retried(tmp_path, monkeypatch):
    client, calls = _coach_client(tmp_path, monkeypatch, [
        json.dumps({"answer": "Easy runs are for aerobic base.", "preferences": None}),
    ])
    client.post("/api/coach", json={"question": "Why easy runs?"})
    assert len(calls) == 1


def test_a_pinned_long_day_is_the_only_long_run():
    from datetime import date
    from app.domain.plan import build_plan
    anchors = {"easy": 540, "threshold": 420, "thresholdSource": "goal", "easyLabel": "9:00", "thresholdLabel": "7:00", "goalLabel": "8:00"}
    plan = build_plan(as_of=date(2026, 12, 20), week_start=date(2026, 12, 21), activities=[], load_today={"tsb": -5, "acwr": 1.0, "ctl": 50},
                      recovery=None, anchors=anchors, goal_seconds=4 * 3600, pr_comparison=None,
                      available_days=["Monday", "Tuesday", "Wednesday", "Friday", "Sunday"], run_day_miles={"Sunday": 16},
                      full_rest_days=["Thursday", "Saturday"], season_miles=40, long_run_miles=16, run_workouts="balanced")
    runs = {row["weekday"]: s for row in plan["days"] for s in row["sessions"] if s["sport"] == "running"}
    assert [day for day, s in runs.items() if s["distanceMeters"] >= 10 * 1609.344] == ["Sunday"]
    assert runs["Sunday"]["title"] == "Long run"
    assert any("Threshold" in s["title"] for s in runs.values())
    assert plan["plannedRunMiles"] == 40
