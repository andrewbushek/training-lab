"""The road to race day: calendar, step-up limits, saving, and how a week draws from it."""
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app.domain import season
from app.main import create_app
from app.services import coach
from app.store.memory import JsonStore, load_sample

AS_OF = date(2026, 11, 3)  # a Tuesday
RACE = {"id": "race1", "name": "Synthetic Marathon", "date": "2026-12-13", "sport": "running",
        "distanceKm": 42.195, "goalSeconds": 10800, "legs": []}
MONDAYS = season.season_mondays(AS_OF, date(2026, 12, 13))
BASIS = {"recentPeakMiles": 40.0, "recentAverageMiles": 36.0, "recentLongestRunMiles": 15.0, "weeksOfHistory": 6}


def draft(miles, longs):
    weeks = [{"weekStart": monday.isoformat(), "phase": "build", "miles": m, "longRunMiles": l,
              "downWeek": False, "workout": "5 x 1 mile at 6:30/mi", "focus": "Build."}
             for monday, m, l in zip(MONDAYS, miles, longs)]
    return season.SeasonDraft.model_validate({"summary": "Build, then taper.", "goalRead": "A stretch.", "weeks": weeks})


def test_calendar_runs_from_this_week_through_race_week():
    assert [day.isoformat() for day in MONDAYS] == ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07"]
    assert all(day.weekday() == 0 for day in MONDAYS)
    assert season.season_mondays(AS_OF, date(2026, 10, 1)) == []
    assert len(season.season_mondays(AS_OF, date(2028, 1, 1))) == season.MAX_WEEKS


def test_a_sensible_season_is_saved_as_written():
    weeks, notes = season.apply_limits(draft([42, 44, 46, 40, 32, 12], [16, 17, 18, 14, 10, 0]), MONDAYS, BASIS)
    assert notes == []
    assert [week["miles"] for week in weeks] == [42, 44, 46, 40, 32, 12]
    assert weeks[-1]["phase"] == "race"
    assert weeks[-2]["phase"] == "taper" and weeks[-3]["phase"] == "taper"


def test_a_jump_is_trimmed_to_the_step_up_limit_and_explained():
    weeks, notes = season.apply_limits(draft([60, 44, 46, 40, 30, 10], [20, 17, 18, 14, 10, 0]), MONDAYS, BASIS)
    assert weeks[0]["miles"] == 44  # 40 x 1.10
    assert weeks[0]["longRunMiles"] == 17  # 15 + 2
    assert any("trimmed to 44 mi" in note for note in notes)
    assert any("long run" in note for note in notes)


def test_steps_build_from_the_biggest_week_not_the_last_one():
    # A down week does not lower the ceiling for the week after it.
    weeks, notes = season.apply_limits(draft([44, 30, 48, 40, 30, 10], [16, 12, 18, 14, 10, 0]), MONDAYS, BASIS)
    assert weeks[2]["miles"] == 48 and not any("16 Nov" in note for note in notes)


def test_the_last_two_weeks_come_down_and_race_week_is_capped():
    weeks, notes = season.apply_limits(draft([44, 47, 50, 50, 50, 45], [16, 18, 20, 20, 20, 12]), MONDAYS, BASIS)
    peak = max(week["miles"] for week in weeks[:-1])
    assert weeks[-3]["miles"] <= peak * 0.9 + 0.5
    assert weeks[-2]["miles"] <= peak * 0.75 + 0.5
    assert weeks[-1]["miles"] <= season.RACE_WEEK_CAP_MILES
    assert any("taper" in note for note in notes)


def test_weeks_that_do_not_match_the_calendar_are_refused():
    wrong = draft([42, 44, 46, 40, 32, 12], [16, 17, 18, 14, 10, 0])
    wrong.weeks.pop()
    with pytest.raises(ValueError):
        season.apply_limits(wrong, MONDAYS, BASIS)


def test_a_saved_season_stops_counting_when_the_race_or_goal_changes():
    record = season.build_record(draft=draft([42, 44, 46, 40, 32, 12], [16, 17, 18, 14, 10, 0]), mondays=MONDAYS,
                                 basis=BASIS, race=RACE, as_of=AS_OF, created_at="2026-11-03T00:00:00+00:00")
    assert season.is_current(record, RACE)
    assert not season.is_current(record, {**RACE, "date": "2026-12-20"})
    assert not season.is_current(record, {**RACE, "goalSeconds": 10500})
    assert not season.is_current(None, RACE)
    assert season.week_for(record, date(2026, 11, 9))["miles"] == 44
    assert season.week_for(record, date(2027, 1, 4)) is None


def test_weekly_history_counts_runs_only_and_marks_the_current_week():
    activities = [
        {"sport": "running", "date": "2026-10-27", "distanceMeters": 16093.44},
        {"sport": "running", "date": "2026-10-29", "distanceMeters": 8046.72},
        {"sport": "cycling", "date": "2026-10-28", "distanceMeters": 40000},
        {"sport": "running", "date": "2026-11-02", "distanceMeters": 4828.03},
    ]
    history = season.weekly_history(activities, AS_OF, weeks=3)
    assert [row["weekStart"] for row in history] == ["2026-10-19", "2026-10-26", "2026-11-02"]
    assert history[1] == {"weekStart": "2026-10-26", "miles": 15.0, "longestRunMiles": 10.0, "runs": 2, "partial": False}
    assert history[2]["partial"] is True and history[2]["miles"] == 3.0
    basis = season.basis_from_history(history)
    assert basis["recentPeakMiles"] == 15.0 and basis["recentLongestRunMiles"] == 10.0


# --- API: the week draws its total and long run from the saved season ---

@pytest.fixture
def store(tmp_path):
    base = load_sample()
    base["asOf"] = AS_OF.isoformat()
    base["athlete"] = {**(base.get("athlete") or {}), "races": [RACE], "primaryRaceId": "race1"}
    return JsonStore(tmp_path / "overlay.json", sample=True, base_payload=base)


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("K_SERVICE", raising=False)
    with TestClient(create_app(store)) as test_client:
        yield test_client


def saved_season():
    return season.build_record(draft=draft([42, 44, 46, 40, 32, 12], [16, 17, 18, 14, 10, 0]), mondays=MONDAYS,
                               basis=BASIS, race=RACE, as_of=AS_OF, created_at="2026-11-03T00:00:00+00:00")


def test_without_a_season_the_plan_says_one_can_be_built(client):
    plan = client.get("/api/plan").json()
    assert plan["season"]["available"] is False
    assert plan["seasonWeek"] is None
    assert plan["basis"]["method"] == "rules-based"


def test_next_week_steps_up_with_the_season(client, store):
    store.update_season(saved_season())
    this_week = client.get("/api/plan").json()
    next_week = client.get("/api/plan?week_offset=1").json()
    assert this_week["season"]["available"] is True
    assert this_week["season"]["weekNumber"] == 1 and this_week["season"]["totalWeeks"] == 6
    assert this_week["seasonWeek"]["miles"] == 42 and next_week["seasonWeek"]["miles"] == 44
    assert next_week["basis"]["method"] == "season-plan"
    if not next_week["forcedNote"]:
        assert next_week["targetMiles"] == 44
        longest = max(row["distanceMeters"] for day in next_week["days"] for row in day["sessions"] if row.get("sport") == "running")
        assert abs(longest / 1609.344 - 17) < 0.2


def test_the_hard_day_carries_the_seasons_key_session(client, store):
    store.update_season(saved_season())
    plan = client.get("/api/plan?week_offset=1").json()
    planned = [session for day in plan["days"] for session in day["sessions"] if session["status"] == "planned" and session["sport"] == "running"]
    workouts = [session for session in planned if session.get("fromSeason")]
    if not plan["forcedNote"]:
        assert len(workouts) == 1 and workouts[0]["title"] == "Workout"
        session = workouts[0]
        assert session["paceLabel"] == "6:30 /mi"
        assert session["workoutSegments"][1]["count"] == 5
        assert sum(s["count"] * s["distanceMeters"] for s in session["workoutSegments"]) == pytest.approx(session["distanceMeters"])
        assert "Complete workout" in session["workoutNote"]
        assert workouts[0]["purpose"] == "Build."
        assert not any("3 × 3 minutes" in step for session in planned for step in session.get("workoutSteps", []))


def test_a_long_run_key_session_goes_on_the_long_run(client, store):
    record = saved_season()
    for week in record["weeks"]:
        week["workout"] = "17 mi long run with the last 4 at 6:52/mi"
    store.update_season(record)
    plan = client.get("/api/plan?week_offset=1").json()
    if not plan["forcedNote"]:
        long_run = next(session for day in plan["days"] for session in day["sessions"] if session["title"] == "Long run")
        assert long_run["fromSeason"] is True
        assert long_run["paceLabel"] == "6:52 /mi"
        assert sum(s["count"] * s["distanceMeters"] for s in long_run["workoutSegments"]) == pytest.approx(long_run["distanceMeters"])
        assert long_run["workoutSegments"][1]["distanceMeters"] / 1609.344 == pytest.approx(4, abs=.002)


def test_an_old_fixed_weekly_total_no_longer_freezes_later_weeks(client, store):
    store.update_plan_preferences({"mileageMiles": 40})  # saved before seasons existed: no week attached
    assert client.get("/api/plan?week_offset=1").json()["preferences"]["mileageMiles"] == 40
    store.update_season(saved_season())
    plan = client.get("/api/plan?week_offset=1").json()
    assert plan["preferences"]["mileageMiles"] is None
    assert plan["seasonWeek"]["miles"] == 44


def test_asking_for_a_total_applies_to_that_week_only(client, store):
    store.update_season(saved_season())
    saved = client.post("/api/plan", json={"mileageMiles": 30, "weekOffset": 0}).json()
    assert saved["preferences"]["mileageMiles"] == 30
    assert store.snapshot().plan_preferences["weekMiles"] == {"2026-11-02": 30}
    assert store.snapshot().plan_preferences["mileageMiles"] is None  # never a standing total
    next_week = client.get("/api/plan?week_offset=1").json()
    assert next_week["preferences"]["mileageMiles"] is None
    assert next_week["seasonWeek"]["miles"] == 44


def test_saving_one_week_never_erases_another_weeks_ask(client, store):
    store.update_season(saved_season())
    client.post("/api/plan", json={"mileageMiles": 30, "weekOffset": 0})
    # The schedule editor on "Next week" saves a change with no weekly total of its own.
    client.post("/api/plan", json={"mileageMiles": None, "weekOffset": 1, "strengthSessions": 2})
    assert store.snapshot().plan_preferences["weekMiles"] == {"2026-11-02": 30}
    assert client.get("/api/plan").json()["preferences"]["mileageMiles"] == 30
    client.post("/api/plan", json={"mileageMiles": 50, "weekOffset": 1})
    assert store.snapshot().plan_preferences["weekMiles"] == {"2026-11-02": 30, "2026-11-09": 50}
    # Clearing this week's ask leaves next week's alone.
    client.post("/api/plan", json={"mileageMiles": None, "weekOffset": 0})
    assert store.snapshot().plan_preferences["weekMiles"] == {"2026-11-09": 50}


def test_a_weekly_ask_does_not_come_back_as_a_standing_total_when_the_season_ends(client, store):
    store.update_season(saved_season())
    client.post("/api/plan", json={"mileageMiles": 60, "weekOffset": 1})
    store.update_season({**saved_season(), "goalSeconds": 1})  # the goal changed: the season is stale
    plan = client.get("/api/plan").json()
    assert plan["season"]["stale"] is True and plan["preferences"]["mileageMiles"] is None


def test_a_recovery_week_still_eases_a_season_week(client, store):
    store.update_season(saved_season())
    normal = client.get("/api/plan?week_offset=1").json()
    client.post("/api/plan", json={"weekFeel": "recovery", "weekOffset": 1})
    eased = client.get("/api/plan?week_offset=1").json()
    if not normal["forcedNote"]:
        assert eased["targetMiles"] == pytest.approx(normal["targetMiles"] * 0.75, abs=0.2)


def test_pinned_days_are_never_squeezed_by_a_small_season_week(client, store):
    store.update_season(saved_season())
    pins = {"runDayMiles": {"Tuesday": 8, "Thursday": 8, "Saturday": 16}, "weekOffset": 1}
    week = season.week_for(store.snapshot().season, date(2026, 11, 9))
    week["miles"] = 20
    store.update_season({**store.snapshot().season, "weeks": [week if row["weekStart"] == "2026-11-09" else row for row in store.snapshot().season["weeks"]]})
    plan = client.post("/api/plan", json=pins).json()
    if not plan["forcedNote"]:
        assert plan["targetMiles"] == 32
        tuesday = next(day for day in plan["days"] if day["weekday"] == "Tuesday")
        assert abs(tuesday["sessions"][0]["distanceMeters"] / 1609.344 - 8) < 0.05


def test_an_old_saved_draft_without_new_fields_still_matches():
    from app.main import _same_preferences
    from app.domain.plan_preferences import PlanPreferences
    posted = PlanPreferences(mileageMiles=40).model_dump()
    old = {key: value for key, value in posted.items() if key != "weekMiles"}
    assert _same_preferences({**old, "mileageWeek": None}, posted) is True
    assert _same_preferences({**old, "mileageMiles": 41}, posted) is False
    assert _same_preferences(None, posted) is False


def test_miles_already_run_this_week_raise_the_starting_point():
    basis = {**BASIS, "recentPeakMiles": 45.0, "currentWeekMiles": 60.0}
    weeks, notes = season.apply_limits(draft([50, 64, 60, 50, 40, 12], [16, 17, 18, 14, 10, 0]), MONDAYS, basis)
    assert weeks[0]["miles"] == 60  # never planned below what is already logged
    assert weeks[1]["miles"] == 64 and not any("9 Nov" in note for note in notes)


def test_a_two_week_season_still_tapers_from_the_recent_peak():
    mondays = MONDAYS[-2:]
    weeks = [{"weekStart": day.isoformat(), "phase": "taper", "miles": m, "longRunMiles": l, "downWeek": False, "workout": "None", "focus": "Rest."}
             for day, m, l in zip(mondays, [55, 20], [12, 0])]
    short = season.SeasonDraft.model_validate({"summary": "Taper.", "goalRead": "Fine.", "weeks": weeks})
    result, notes = season.apply_limits(short, mondays, {**BASIS, "recentPeakMiles": 50.0})
    assert result[0]["miles"] <= 50 * 0.75 + 0.01 and any("taper" in note for note in notes)


def test_after_time_off_the_first_weeks_are_not_capped_near_zero():
    weeks, _ = season.apply_limits(draft([12, 15, 18, 15, 14, 8], [5, 6, 7, 6, 5, 0]), MONDAYS, {**BASIS, "recentPeakMiles": 0.0, "recentLongestRunMiles": 3.0})
    assert weeks[0]["miles"] == 12 and weeks[1]["miles"] == 15


def test_race_day_is_on_the_plan_and_the_days_after_are_rest(client, store):
    record = saved_season()
    store.update_season(record)
    base = store._base
    base["asOf"] = "2026-12-08"  # Tuesday of race week
    plan = client.get("/api/plan").json()
    sunday = next(day for day in plan["days"] if day["date"] == "2026-12-13")
    assert sunday["sessions"][0]["title"] == "Race day" and sunday["sessions"][0]["race"] is True
    assert abs(sunday["sessions"][0]["distanceMeters"] - 42195) < 1
    # Race week's miles are the running before the race; the race is not counted in them.
    assert plan["plannedRunMiles"] + plan["loggedMiles"] <= plan["targetMiles"] + 0.2
    assert not any(session["title"] == "Long run" for day in plan["days"] for session in day["sessions"])


def test_a_half_marathon_without_its_own_goal_gets_no_marathon_goal():
    from app.services.views import season_inputs
    from app.store.memory import Snapshot
    half = {**RACE, "distanceKm": 21.0975, "goalSeconds": None}
    snapshot = Snapshot({"asOf": AS_OF.isoformat(), "athlete": {"races": [half], "primaryRaceId": "race1", "goalMarathonSeconds": 10800}, "activities": []}, sample=False)
    snapshot.athlete = {"races": [half], "primaryRaceId": "race1", "goalMarathonSeconds": 10800}
    inputs = season_inputs(snapshot)
    assert inputs["goalSeconds"] is None and inputs["paces"]["goalPerMile"] is None


def test_a_season_for_a_changed_race_is_marked_stale(client, store):
    store.update_season({**saved_season(), "raceDate": "2026-12-20"})
    plan = client.get("/api/plan").json()
    assert plan["season"]["available"] is False and plan["season"]["stale"] is True
    assert plan["seasonWeek"] is None


def test_season_context_carries_numbers_and_dates_only(client, store):
    from app.services.views import season_inputs
    snapshot = store.snapshot()
    inputs = season_inputs(snapshot)
    context = coach.build_season_context(inputs)
    assert context["weekStarts"] == [day.isoformat() for day in MONDAYS]
    assert context["race"]["date"] == "2026-12-13" and context["race"]["goalSeconds"] == 10800
    assert "Synthetic Marathon" not in str(context)
    assert context["limits"]["weekStepRatio"] == season.WEEK_STEP_RATIO


def test_building_a_season_saves_what_coach_wrote_within_limits(client, store, monkeypatch):
    import json
    answer = draft([60, 44, 46, 40, 32, 12], [16, 17, 18, 14, 10, 0]).model_dump(mode="json")
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"answer": "```json\n" + json.dumps(answer) + "\n```", "model": "sonnet"})

    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(coach.httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **{k: v for k, v in kwargs.items() if k != "transport"}))
    monkeypatch.setattr(coach, "_service_id_token", lambda origin: "token")
    monkeypatch.setenv("COACH_ENABLED", "true")
    monkeypatch.setenv("COACH_SERVICE_URL", "https://coach-abc-uc.a.run.app")
    response = client.post("/api/season")
    assert response.status_code == 200, response.text
    assert seen["path"] == "/season"
    assert "Synthetic Marathon" not in json.dumps(seen["body"])
    saved = store.snapshot().season
    assert saved["raceDate"] == "2026-12-13" and len(saved["weeks"]) == 6
    assert saved["weeks"][0]["miles"] <= max(saved["basis"]["recentPeakMiles"] * 1.10, saved["basis"]["recentPeakMiles"] + 3) + 0.5
    assert response.json()["season"]["available"] is True


def test_a_malformed_season_is_not_saved(client, store, monkeypatch):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"answer": "Here is your plan!", "model": "sonnet"}))
    real_client = httpx.AsyncClient
    monkeypatch.setattr(coach.httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **{k: v for k, v in kwargs.items() if k != "transport"}))
    monkeypatch.setattr(coach, "_service_id_token", lambda origin: "token")
    monkeypatch.setenv("COACH_ENABLED", "true")
    monkeypatch.setenv("COACH_SERVICE_URL", "https://coach-abc-uc.a.run.app")
    assert client.post("/api/season").status_code == 503
    assert store.snapshot().season is None


def test_building_needs_coach_and_a_race(client):
    assert client.post("/api/season").status_code == 503


def test_an_overlong_or_chatty_answer_is_tidied_not_refused():
    from app.services.coach import tidy_runs, tidy_season
    answer = draft([42, 44, 46, 40, 32, 12], [16, 17, 18, 14, 10, 0]).model_dump(mode="json")
    answer["goalRead"] = "It is a stretch. " * 80
    answer["confidence"] = "high"
    answer["weeks"][0]["note"] = "extra"
    answer["weeks"][0]["focus"] = "x" * 500
    tidy = season.SeasonDraft.model_validate(tidy_season(answer))
    assert len(tidy.goalRead) <= 800 and tidy.goalRead.endswith("stretch.")
    assert len(tidy.weeks[0].focus) <= 260
    # Numbers and vocabulary are still strict: a bad phase or week is refused, not repaired.
    answer["weeks"][1]["phase"] = "mega"
    with pytest.raises(Exception):
        season.SeasonDraft.model_validate(tidy_season(answer))
    from app.domain.verdict import VerdictReply
    runs = VerdictReply.model_validate(tidy_runs({"note": "hi", "runs": [{"id": 101, "kind": "easy", "hard": False, "summary": "Easy. " * 60, "reason": "", "confidence": 0.9}]}))
    assert runs.runs[0].id == "101" and len(runs.runs[0].summary) <= 200
