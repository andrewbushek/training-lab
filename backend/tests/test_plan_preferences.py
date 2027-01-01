"""Saved intent and constrained current-week scheduling, using synthetic data."""

from copy import deepcopy
from datetime import date
import json

from fastapi.testclient import TestClient
import pytest

from app.domain.plan import WEEKDAYS, build_plan, pace_anchors
from app.domain.plan_preferences import DEFAULT_DAYS, PlanPreferences
from app.main import create_app
from app.services.coach import build_context
from app.store.firestore import FirestoreStore
from app.store.memory import JsonStore, Snapshot

MILE = 1609.344


def make_plan(**overrides):
    options = dict(
        as_of=date(2026, 11, 2), activities=[], load_today=None,
        recovery=None, anchors=pace_anchors([], 14400), goal_seconds=14400,
        pr_comparison=None, mileage_miles=40,
    )
    options.update(overrides)
    return build_plan(**options)


def new_runs(plan):
    return [(row, session) for row in plan["days"] for session in row["sessions"]
            if session["sport"] == "running" and session["status"] == "planned"]


@pytest.mark.parametrize("weekday", WEEKDAYS)
def test_one_available_day_can_run_including_wednesday_and_is_capped(weekday):
    plan = make_plan(mileage_miles=80, available_days=[weekday])
    runs = new_runs(plan)
    assert len(runs) == 1
    assert runs[0][0]["weekday"] == weekday
    assert runs[0][1]["distanceMeters"] <= round(20 * MILE)
    assert plan["plannedRunMiles"] == 20
    assert plan["unscheduledMiles"] == 60
    assert "unscheduled" in plan["scheduleNote"]


def test_long_run_moves_to_sunday_when_saturday_is_blocked():
    plan = make_plan(available_days=["Monday", "Thursday", "Sunday"])
    assert next(row for row, run in new_runs(plan) if run["title"] == "Long run")["weekday"] == "Sunday"
    assert all(row["weekday"] != "Saturday" for row, _ in new_runs(plan))
    assert plan["unscheduledMiles"] == 0


def test_explicit_no_run_days_and_zero_mileage_mean_rest():
    for options in ({"available_days": []}, {"mileage_miles": 0}):
        plan = make_plan(**options)
        assert new_runs(plan) == []
        assert all(session["sport"] == "rest" for row in plan["days"] for session in row["sessions"])
    assert make_plan(mileage_miles=0)["targetMiles"] == 0
    assert make_plan(available_days=[])["unscheduledMiles"] == 40


def test_logged_today_and_past_are_preserved_on_blocked_days_and_not_allocated_again():
    activities = [
        {"id": "past", "sport": "running", "date": "2026-11-02", "name": "Logged Monday", "distanceMeters": 5 * MILE},
        {"id": "today", "sport": "running", "date": "2026-11-04", "name": "Logged today", "distanceMeters": 5 * MILE},
    ]
    plan = make_plan(as_of=date(2026, 11, 4), activities=activities,
                     mileage_miles=20, available_days=["Thursday"])
    assert plan["loggedMiles"] == 10
    assert plan["today"]["sessions"][0]["title"] == "Logged today"
    assert plan["today"]["sessions"][0]["status"] == "done"
    assert plan["days"][0]["sessions"][0]["title"] == "Logged Monday"
    assert sum(session["distanceMeters"] for _, session in new_runs(plan)) == round(10 * MILE)
    assert plan["plannedRunMiles"] == 20
    assert plan["unscheduledMiles"] == 0


def test_today_with_actuals_is_not_new_capacity_even_when_available():
    plan = make_plan(as_of=date(2026, 11, 4), mileage_miles=40,
                     available_days=["Wednesday", "Thursday"],
                     activities=[{"sport": "running", "date": "2026-11-04", "distanceMeters": 10 * MILE}])
    assert [row["weekday"] for row, _ in new_runs(plan)] == ["Thursday"]
    assert plan["plannedRunMiles"] == 30
    assert plan["unscheduledMiles"] == 10


def test_recovery_adjusts_target_without_changing_saved_requested_goal():
    plan = make_plan(mileage_miles=40, recovery={"easeOff": True, "lowDays": 3, "daysRead": 7})
    assert plan["targetMiles"] == 28
    assert plan["weekFeel"] == "recovery"
    assert plan["forcedNote"]


@pytest.fixture
def store(tmp_path):
    return JsonStore(tmp_path / "synthetic.json", sample=True, base_payload={"asOf": "2026-11-02"})


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("K_SERVICE", raising=False)
    return TestClient(create_app(store))


def test_empty_profile_does_not_invent_training_volume(client):
    before = client.get("/api/plan").json()
    assert before["preferences"] == PlanPreferences().model_dump()
    assert before["preferences"]["availableDays"] == DEFAULT_DAYS
    assert before["targetMiles"] == 0
    after = client.post("/api/plan", json={"mileageMiles": None}).json()
    assert after == before


def test_save_roundtrip_survives_store_reload_and_updates_today(client, store):
    preferences = {"mileageMiles": 0, "weekFeel": "normal", "availableDays": [],
                   "doubleDays": [], "note": "Personal scheduling constraint"}
    preferences = PlanPreferences(**preferences).model_dump()
    saved = client.post("/api/plan", json=preferences)
    assert saved.status_code == 200
    assert saved.json()["preferences"] == preferences
    assert saved.headers["cache-control"] == "no-store, private"
    assert client.get("/api/plan").json()["preferences"] == preferences
    reloaded = JsonStore(store.path, sample=True, base_payload={"asOf": "2026-11-02"})
    with TestClient(create_app(reloaded)) as again:
        assert again.get("/api/plan").json()["preferences"] == preferences
        assert again.get("/api/today").json()["session"]["sport"] == "rest"
    assert reloaded.snapshot().to_dict()["planPreferences"] == preferences


@pytest.mark.parametrize("invalid", [
    {"mileageMiles": -1}, {"mileageMiles": 81}, {"mileageMiles": True},
    {"mileageMiles": "40"}, {"weekFeel": None}, {"weekFeel": "race"},
    {"availableDays": None}, {"availableDays": ["Funday"]},
    {"availableDays": ["Monday", "Monday"]}, {"doubleDays": None},
    {"availableDays": [], "doubleDays": ["Tuesday"]},
    {"doubleDays": ["Funday"]}, {"note": None}, {"note": "x" * 2001},
])
def test_invalid_preferences_never_overwrite_saved_intent(client, invalid):
    original = client.post("/api/plan", json={"mileageMiles": 25, "availableDays": ["Wednesday"]}).json()["preferences"]
    response = client.post("/api/plan", json=invalid)
    assert response.status_code == 422
    assert client.get("/api/plan").json()["preferences"] == original


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e309"])
def test_nonfinite_goals_are_validation_errors(client, value):
    response = client.post("/api/plan", content='{"mileageMiles":' + value + '}',
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert client.get("/api/plan").json()["preferences"]["mileageMiles"] is None


def test_saved_requested_goal_stays_distinct_from_recovery_target(client, store):
    # Three low-recovery days: poor sleep and a flat Body Battery together.
    low_days = ["2026-10-31", "2026-11-01", "2026-11-02"]
    store._base["sleep"] = [{"date": day, "overallScore": 48} for day in [*low_days, "2026-10-30"]]
    store._base["wellness"] = [{"date": day, "bodyBatteryHigh": 35} for day in low_days] + [{"date": "2026-10-30", "bodyBatteryHigh": 80}]
    plan = client.post("/api/plan", json={"mileageMiles": 40, "weekFeel": "hard"}).json()
    assert plan["preferences"]["mileageMiles"] == 40
    assert plan["preferences"]["weekFeel"] == "hard"
    assert plan["targetMiles"] == 28
    assert client.get("/api/plan").json()["preferences"] == plan["preferences"]


def test_firestore_preferences_use_dedicated_document_and_invalidate_snapshot():
    documents = {("meta", "sync"): {"asOf": "2026-11-02"}}

    class Doc:
        def __init__(self, key):
            self.key = key

        @property
        def exists(self):
            return self.key in documents

        def get(self):
            return self

        def to_dict(self):
            return deepcopy(documents.get(self.key))

        def set(self, value):
            documents[self.key] = deepcopy(value)

    class Collection:
        def __init__(self, name):
            self.name = name

        def document(self, identifier):
            return Doc((self.name, identifier))

        def stream(self):
            return [Doc(key) for key in documents if key[0] == self.name]

    class Db:
        def collection(self, name):
            return Collection(name)

    store = FirestoreStore.__new__(FirestoreStore)
    store.db, store._cache, store._cached_at = Db(), None, 0
    assert store.snapshot().plan_preferences == {}
    preferences = PlanPreferences(mileageMiles=35, availableDays=["Wednesday"]).model_dump()
    store.update_plan_preferences(preferences)
    assert store._cache is None
    assert documents[("settings", "plan")] == preferences
    assert store.snapshot().plan_preferences == preferences


def test_external_coach_context_only_contains_validated_numeric_and_enum_preferences():
    preferences = PlanPreferences(mileageMiles=35, availableDays=["Wednesday"],
                                  note="Private scheduling note must stay local").model_dump()
    snapshot = Snapshot({"asOf": "2026-11-02", "planPreferences": preferences}, sample=True)
    context = build_context(snapshot)
    assert context["planPreferences"] == {key: preferences[key] for key in ("mileageMiles", "weekFeel", "availableDays", "doubleDays", "runDayMiles", "datedRunMiles", "fullRestDays", "strengthSessions", "strengthEquipment", "strengthDays", "runWorkouts", "rideDays", "datedRides")}
    assert "Private scheduling" not in json.dumps(context)
    assert "note" not in context["planPreferences"]
    for bad in ({**preferences, "availableDays": ["Injected free text"]},
                {**preferences, "mileageMiles": float("inf")},
                {**preferences, "weekFeel": "Injected free text"},
                {**preferences, "runDayMiles": {"Injected free text": 3}},
                {**preferences, "fullRestDays": ["Injected free text"]},
                {**preferences, "strengthEquipment": "Injected free text"},
                {**preferences, "runWorkouts": "Injected free text"},
                {**preferences, "strengthSessions": 4},
                {**preferences, "strengthEquipment": "Injected free text", "strengthDays": ["Injected free text"]}):
        snapshot.plan_preferences = bad
        assert "planPreferences" not in build_context(snapshot)


def test_next_week_uses_current_recovery_and_saved_days_without_rewriting_history():
    activities = [{"id": "today", "sport": "running", "date": "2026-11-08", "name": "Completed", "distanceMeters": 8 * MILE}]
    original = deepcopy(activities)
    plan = make_plan(as_of=date(2026, 11, 8), week_start=date(2026, 11, 9), activities=activities,
                     recovery={"easeOff": True, "lowDays": 3, "daysRead": 7}, available_days=["Tuesday", "Thursday"],
                     run_day_miles={"Tuesday": 5, "Thursday": 5}, mileage_miles=10)
    assert plan["weekStart"] == "2026-11-09"
    assert plan["loggedMiles"] == 0
    assert plan["targetMiles"] == 7
    assert all(row["relation"] == "upcoming" for row in plan["days"])
    assert {row["weekday"] for row, _ in new_runs(plan)} <= {"Tuesday", "Thursday"}
    assert activities == original
    assert plan["forcedNote"] and "recovery" in plan["forcedNote"].lower()


def test_empty_past_day_is_not_presented_as_a_completed_rest_workout():
    plan = make_plan(as_of=date(2026, 11, 4), activities=[])
    for day in plan["days"][:2]:
        assert day["sessions"][0]["status"] == "unrecorded"
        assert "No activity recorded" == day["sessions"][0]["title"]
