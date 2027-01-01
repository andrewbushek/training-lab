"""Run intent, general strength suggestions and privacy boundaries: synthetic data only."""
from datetime import date
from itertools import combinations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.plan import WEEKDAYS, build_plan, pace_anchors
from app.domain.plan_preferences import PlanPreferences
from app.main import create_app
from app.services.coach import build_context
from app.store.memory import JsonStore, Snapshot

MILE = 1609.344


def plan(**kwargs):
    inputs = dict(as_of=date(2026, 11, 2), activities=[], load_today=None, recovery=None,
                  anchors=pace_anchors([], None), goal_seconds=None, pr_comparison=None,
                  available_days=["Tuesday", "Thursday", "Saturday"],
                  run_day_miles={"Tuesday": 3, "Thursday": 3, "Saturday": 5},
                  strength_sessions=2, run_workouts="easy")
    inputs.update(kwargs)
    return build_plan(**inputs)


def strength_days(result):
    return [row for row in result["days"] if any(s["sport"] == "strength" and s["status"] == "planned" for s in row["sessions"])]


GOAL = 4 * 3600 + 10 * 60  # a 4:10 marathon goal gives the planner a threshold pace


QUALITY_WORDS = ("threshold", "tempo", "interval", "goal-pace")


def long_days(result):
    """Long runs, plus any 13+ mile run that is not a quality session."""
    return {i for i, row in enumerate(result["days"]) if any(
        s["sport"] == "running" and ("long" in s["title"].lower() or (
            (s.get("distanceMeters") or 0) >= 8 * MILE and not any(w in s["title"].lower() for w in QUALITY_WORDS)))
        for s in row["sessions"])}


def hard_days(result):
    return long_days(result) | {i for i, row in enumerate(result["days"]) if any(
        s["sport"] == "running" and any(w in s["title"].lower() for w in QUALITY_WORDS) for s in row["sessions"])}


def assert_placement_rules(result, full_rest=()):
    """Every rule the planner promises about when to lift."""
    days = result["days"]
    hard, long = hard_days(result), long_days(result)
    selected = [i for i, row in enumerate(days) if row in strength_days(result)]
    for i in selected:
        row = days[i]
        assert i not in long, f"lift on the long-run day: {row['weekday']}"
        assert i + 1 not in hard, f"lift the day before a long/hard run: {row['weekday']}"
        assert i - 1 not in hard, f"lift the day after a long/hard run: {row['weekday']}"
        assert row["weekday"] not in full_rest
        assert row["relation"] != "past"
        sports = [s["sport"] for s in row["sessions"]]
        assert sports[-1] == "strength" and set(sports) <= {"running", "strength"}
        if "running" in sports:
            assert row["sessions"][-1]["placement"] in {"after-easy-run", "after-hard-run"}
    assert all(min(abs(a - b), 7 - abs(a - b)) > 1 for a, b in combinations(selected, 2))
    if selected:
        assert any(all(s["sport"] == "rest" for s in row["sessions"]) for row in days), "no full rest day left"
    for weekday in full_rest:
        assert all(s["sport"] == "rest" for s in days[WEEKDAYS.index(weekday)]["sessions"])


def test_pinned_miles_define_week_without_history_and_short_runs_are_not_discarded():
    result = plan(run_day_miles={"Tuesday": .5, "Thursday": 3, "Saturday": 5})
    assert result["targetMiles"] == 8.5
    for row in result["days"]:
        if row["weekday"] in {"Tuesday", "Thursday", "Saturday"}:
            requested = {"Tuesday": .5, "Thursday": 3, "Saturday": 5}[row["weekday"]]
            assert row["sessions"][0]["distanceMeters"] == round(requested * MILE)
    assert result["unscheduledMiles"] == 0


def test_partial_distances_stay_fixed_and_blank_days_share_remaining_total():
    result = plan(mileage_miles=18, run_day_miles={"Tuesday": 2})
    assert result["days"][1]["sessions"][0]["distanceMeters"] == round(2 * MILE)
    assert result["plannedRunMiles"] == 18


def test_recovery_reductions_are_explicit_and_do_not_mutate_saved_distances():
    distances = {"Tuesday": 3, "Thursday": 3, "Saturday": 5}
    result = plan(run_day_miles=distances, recovery={"easeOff": True, "lowDays": 3, "daysRead": 7})
    assert result["targetMiles"] == 7.7
    assert result["plannedRunMiles"] == 7.7
    assert "reduced proportionally" in result["scheduleNote"]
    assert distances == {"Tuesday": 3, "Thursday": 3, "Saturday": 5}
    assert strength_days(result) == []
    assert "not added" in result["strengthPlan"]["notes"][0]


def test_two_strength_sessions_fit_nonrun_days_and_keep_a_rest_day():
    result = plan(full_rest_days=["Sunday"])
    selected = strength_days(result)
    assert len(selected) == 2
    assert all(row["weekday"] not in {"Tuesday", "Thursday", "Saturday", "Sunday"} for row in selected)
    assert result["days"][6]["sessions"][0]["sport"] == "rest"
    assert abs(date.fromisoformat(selected[0]["date"]).day - date.fromisoformat(selected[1]["date"]).day) > 1
    # Two distinct sessions: lower-body strength and single-leg/upper/core.
    assert {row["sessions"][0]["template"] for row in selected} == {"lower", "single"}
    for row in selected:
        session = row["sessions"][0]
        assert 30 <= session["durationMinutes"] <= 45
        assert len(session["exercises"]) == 5
        assert all(exercise["sets"] in {2, 3} for exercise in session["exercises"])
        assert all(exercise["why"] and exercise["effort"] and exercise["restSeconds"] > 0 for exercise in session["exercises"])
        assert len(session["warmupSteps"]) >= 3
        assert "not a medical" in session["safetyNote"] and "Stop for" in session["safetyNote"]
        assert session["placement"] == "open"


def test_crowded_week_does_not_force_strength_or_erase_run_days():
    result = plan(available_days=list(WEEKDAYS), run_day_miles=dict.fromkeys(WEEKDAYS, 2))
    assert not strength_days(result)
    assert all(row["sessions"][0]["sport"] == "running" for row in result["days"])
    assert any("no full rest day" in note for note in result["strengthPlan"]["notes"])


def test_strength_is_never_adjacent_to_long_or_quality_runs():
    result = plan(run_day_miles={"Tuesday": 5, "Thursday": 4, "Saturday": 10}, run_workouts="balanced",
                  anchors=pace_anchors([], GOAL))
    hard = hard_days(result)
    selected = [i for i, row in enumerate(result["days"]) if row in strength_days(result)]
    assert hard and selected
    # Lifting may share a hard day (run first, lift after) but never sits the
    # day before or after one, and never on the long-run day.
    assert all(abs(i - j) != 1 for i in selected for j in hard)
    assert all(i not in long_days(result) for i in selected)


def test_light_week_max_one_easy_session_and_bodyweight_options():
    result = plan(week_feel="recovery")
    selected = strength_days(result)
    assert len(selected) == 1
    session = selected[0]["sessions"][0]
    assert session["durationMinutes"] == 15
    assert session["template"] == "light"
    assert all(exercise["sets"] == 1 for exercise in session["exercises"])
    assert "3/10" in session["effort"]


def test_dumbbells_change_proposal_and_strength_can_be_disabled():
    assert any("Goblet squat" == e["name"] for e in strength_days(plan(strength_equipment="dumbbells"))[0]["sessions"][0]["exercises"])
    assert strength_days(plan(strength_sessions=0)) == []


def test_logged_strength_is_preserved_counts_towards_request_and_is_not_a_run():
    result = plan(as_of=date(2026, 11, 4), activities=[
        {"sport": "strength", "name": "Logged weights", "date": "2026-11-02", "durationSeconds": 1200},
        {"sport": "running", "name": "Logged today", "date": "2026-11-04", "distanceMeters": 2 * MILE},
    ])
    assert result["days"][0]["sessions"][0]["sport"] == "strength"
    assert result["days"][0]["sessions"][0]["durationMinutes"] == 20
    assert result["loggedMiles"] == 2
    assert result["today"]["sessions"][0]["title"] == "Logged today"
    assert len(strength_days(result)) <= 1
    assert all(row["relation"] != "past" for row in strength_days(result))


def test_strength_today_has_a_strength_headline_and_easy_runs_have_proposals():
    result = plan()
    assert result["today"]["sessions"][0]["sport"] == "strength"
    assert result["headline"].startswith("Strength suggested")
    assert result["days"][1]["sessions"][0]["workoutSteps"]


@pytest.mark.parametrize("bad", [
    {"runDayMiles": {"Funday": 2}}, {"runDayMiles": {"Tuesday": 0}},
    {"runDayMiles": {"Tuesday": 21}}, {"runDayMiles": {"Tuesday": True}},
    {"runDayMiles": {"Tuesday": "3"}}, {"runDayMiles": {"Tuesday": float("inf")}},
    {"runDayMiles": {"Wednesday": 2}}, {"mileageMiles": 3, "runDayMiles": {"Tuesday": 4}},
    {"fullRestDays": ["Tuesday"]}, {"fullRestDays": ["Wednesday", "Wednesday"]},
    {"strengthSessions": 4}, {"strengthSessions": -1}, {"strengthSessions": True},
    {"strengthSessions": 1.5}, {"strengthEquipment": "mystery"}, {"strengthEquipment": "Gym"},
    {"runWorkouts": "all-out"}, {"strengthDays": ["Funday"]}, {"strengthDays": ["Monday", "Monday"]},
    {"strengthDays": "Monday"}, {"strengthDays": ["Sunday"], "fullRestDays": ["Sunday"]},
])
def test_bad_preferences_are_rejected(bad):
    with pytest.raises(ValidationError):
        PlanPreferences(**bad)


def test_plan_api_roundtrip_and_validated_schedule_in_coach_context(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("K_SERVICE", raising=False)
    store = JsonStore(tmp_path / "synthetic.json", sample=True, base_payload={"asOf": "2026-11-02"})
    preferences = PlanPreferences(availableDays=["Tuesday", "Thursday", "Saturday"],
        runDayMiles={"Tuesday": 3, "Thursday": 3, "Saturday": 5}, strengthSessions=2,
        fullRestDays=["Sunday"], strengthEquipment="dumbbells", runWorkouts="easy",
        note="PRIVATE strength scheduling note").model_dump()
    with TestClient(create_app(store)) as client:
        saved = client.post("/api/plan", json=preferences)
        assert saved.status_code == 200
        assert saved.json()["preferences"] == preferences
        assert saved.json()["strengthPlan"]["scheduled"] == 2
        assert client.get("/api/plan").json() == saved.json()
        failed = client.post("/api/plan", json={**preferences, "strengthSessions": 4})
        assert failed.status_code == 422
        assert client.get("/api/plan").json()["preferences"] == preferences
    reloaded = JsonStore(store.path, sample=True, base_payload={"asOf": "2026-11-02"})
    assert reloaded.snapshot().plan_preferences == preferences
    context = build_context(Snapshot({"asOf": "2026-11-02", "planPreferences": preferences}, sample=True))
    for key in ("runDayMiles", "strengthSessions", "fullRestDays", "strengthEquipment", "strengthDays", "runWorkouts"):
        assert context["planPreferences"][key] == preferences[key]
    assert "note" not in context["planPreferences"]
    assert "PRIVATE strength scheduling note" not in str(context)


def test_all_run_day_combinations_keep_spacing_rest_and_history_invariants():
    for count in range(8):
        for chosen in combinations(WEEKDAYS, count):
            result = plan(available_days=list(chosen), run_day_miles=dict.fromkeys(chosen, 2))
            selected = strength_days(result)
            assert len(selected) <= 2
            for row in selected:
                if row["weekday"] in chosen:
                    # Fallback: the chosen run stays, first and unchanged; the lift follows it.
                    assert [s["sport"] for s in row["sessions"]] == ["running", "strength"]
                    assert row["sessions"][0]["distanceMeters"] == round(2 * MILE)
                    assert row["sessions"][1]["placement"] == "after-easy-run"
                    assert "Run first, lift after" in row["sessions"][1]["purpose"]
                else:
                    assert row["sessions"][0]["placement"] == "open"
            if selected:
                assert any(all(s["sport"] == "rest" for s in row["sessions"]) for row in result["days"])
            # An open day is always used before a run day when one fits.
            open_used = [row for row in selected if row["weekday"] not in chosen]
            if len(chosen) <= 3:
                assert len(open_used) == len(selected) == 2
            indices = [WEEKDAYS.index(row["weekday"]) for row in selected]
            assert all(min(abs(a - b), 7 - abs(a - b)) > 1 for a, b in combinations(indices, 2))


def test_previous_sunday_long_run_or_strength_blocks_monday_strength():
    for prior in ({"sport": "running", "distanceMeters": 14 * MILE},
                  {"sport": "other", "typeKey": "strength_training"}):
        result = plan(activities=[{**prior, "date": "2026-11-01"}])
        assert result["days"][0]["sessions"][0]["sport"] != "strength"


def test_garmin_strength_type_is_preserved_even_when_normalized_as_other():
    result = plan(activities=[{"sport": "other", "typeKey": "strength_training", "name": "Weights", "date": "2026-11-02", "durationSeconds": 1800}])
    assert result["today"]["sessions"][0]["sport"] == "strength"
    assert result["strengthPlan"]["logged"] == 1


def test_logged_quality_reps_are_respected_even_with_a_generic_activity_name():
    result = plan(as_of=date(2026, 11, 4), activities=[{
        "sport": "running", "name": "Morning run", "date": "2026-11-03", "distanceMeters": 4 * MILE,
        "reps": [{"kind": "work", "pacePerKmSeconds": 300}],
    }])
    assert result["days"][2]["sessions"][0]["sport"] != "strength"
