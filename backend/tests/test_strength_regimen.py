"""Marathoner lifting regimen: placement, progression, taper, gym option and compatibility. Synthetic data only."""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.domain.plan import WEEKDAYS, pace_anchors
from app.domain.plan_preferences import PlanPreferences
from app.domain.strength import BLOCK_EPOCH, block_week, strength_phase, strength_workout
from app.main import create_app
from app.store.memory import JsonStore
from test_strength_planning import GOAL, MILE, assert_placement_rules, long_days, plan, strength_days

SIX_DAY = ["Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def marathon_week(**kwargs):
    """About 42 mi over six days, Monday off, a quality day and a long run: the owner's shape."""
    inputs = dict(available_days=SIX_DAY, run_day_miles={}, mileage_miles=42, full_rest_days=["Monday"],
                  run_workouts="balanced", anchors=pace_anchors([], GOAL), goal_seconds=GOAL)
    inputs.update(kwargs)
    return plan(**inputs)


def test_placement_rules_hold_across_schedules_counts_and_week_types():
    schedules = (SIX_DAY, ["Tuesday", "Thursday", "Saturday", "Sunday"], ["Monday", "Wednesday", "Friday", "Saturday", "Sunday"],
                 ["Tuesday", "Wednesday", "Thursday", "Saturday"], list(WEEKDAYS[:5]))
    for available in schedules:
        for rest in ([], [d for d in WEEKDAYS if d not in available][:1]):
            for sessions in (1, 2, 3):
                for feel in ("normal", "hard", "recovery", "sharpening"):
                    for workouts in ("balanced", "easy"):
                        for as_of in (date(2026, 11, 2), date(2026, 11, 5)):
                            result = marathon_week(available_days=available, full_rest_days=rest, strength_sessions=sessions,
                                                   week_feel=feel, run_workouts=workouts, mileage_miles=None, as_of=as_of)
                            assert_placement_rules(result, rest)
                            assert len(strength_days(result)) <= sessions


def test_six_day_runner_lifts_after_runs_and_never_before_the_long_run():
    result = marathon_week()
    days = result["days"]
    assert long_days(result), "the six-day week has a long run"
    selected = strength_days(result)
    assert len(selected) == 2
    assert_placement_rules(result, ["Monday"])
    assert days[0]["sessions"][0]["sport"] == "rest"  # Monday stays a full rest day
    for row in selected:
        run, lift = row["sessions"][0], row["sessions"][-1]
        assert run["sport"] == "running" and lift["sport"] == "strength"
        assert lift["placement"] in {"after-easy-run", "after-hard-run"}
        assert "lift" in lift["purpose"].lower()
    assert sorted(row["sessions"][-1]["template"] for row in selected) == ["lower", "single"]
    assert [d["weekday"] for d in result["strengthPlan"]["days"]] == [row["weekday"] for row in selected]


def test_hard_day_lifting_is_preferred_over_an_easy_day_when_no_open_day_fits():
    result = marathon_week(strength_sessions=1)
    lift = strength_days(result)[0]["sessions"][-1]
    assert lift["placement"] == "after-hard-run"
    assert "Hard day" in lift["purpose"]


def test_a_long_threshold_day_can_take_a_lift_but_a_medium_long_easy_run_cannot():
    pins = {"Tuesday": 3, "Thursday": 11, "Friday": 5, "Saturday": 15, "Sunday": 11}
    result = marathon_week(available_days=["Tuesday", "Thursday", "Friday", "Saturday", "Sunday"], run_day_miles=pins,
                           full_rest_days=["Monday", "Wednesday"], mileage_miles=None, strength_sessions=1)
    thursday = result["days"][3]
    assert "Threshold" in thursday["sessions"][0]["title"]
    assert [s["sport"] for s in thursday["sessions"]] == ["running", "strength"]
    assert thursday["sessions"][-1]["placement"] == "after-hard-run"
    assert_placement_rules(result, ["Monday", "Wednesday"])
    assert 6 in long_days(result)  # an 11-mile easy Sunday is treated like a long run


def test_easy_only_six_day_runner_falls_back_to_lift_after_easy_runs():
    result = marathon_week(run_workouts="easy", mileage_miles=30)
    assert_placement_rules(result, ["Monday"])
    selected = strength_days(result)
    assert selected
    for row in selected:
        assert row["sessions"][-1]["placement"] == "after-easy-run"
        assert "Run first, lift after" in row["sessions"][-1]["purpose"]


def test_open_day_is_used_before_a_run_day_and_runs_are_unchanged():
    result = marathon_week(available_days=["Tuesday", "Thursday", "Saturday", "Sunday"], full_rest_days=["Monday"], mileage_miles=None)
    assert_placement_rules(result, ["Monday"])
    assert strength_days(result)
    assert all(row["sessions"][-1]["placement"] == "open" for row in strength_days(result))
    base, lifted = marathon_week(strength_sessions=0), marathon_week()
    for before, after in zip(base["days"], lifted["days"]):
        assert [s for s in after["sessions"] if s["sport"] == "running"] == [s for s in before["sessions"] if s["sport"] == "running"]
    assert lifted["plannedRunMiles"] == base["plannedRunMiles"]


def test_pinned_distances_and_run_days_are_respected():
    pins = {"Tuesday": 6, "Wednesday": 5, "Thursday": 7, "Friday": 5, "Saturday": 14, "Sunday": 5}
    result = marathon_week(run_day_miles=pins, mileage_miles=None)
    assert_placement_rules(result, ["Monday"])
    for row in result["days"][1:]:
        assert row["sessions"][0]["sport"] == "running"
        assert row["sessions"][0]["distanceMeters"] == round(pins[row["weekday"]] * MILE)
    # Friday is the day before the 14-mile Saturday and Sunday is the day after it.
    assert {row["weekday"] for row in strength_days(result)}.isdisjoint({"Friday", "Saturday", "Sunday"})


def test_preferred_days_are_used_first_and_unsafe_ones_are_explained():
    result = plan(strength_days=["Wednesday", "Friday"])
    assert [row["weekday"] for row in strength_days(result)] == ["Wednesday", "Friday"]
    blocked = marathon_week(strength_days=["Friday"])
    assert "Friday" not in [row["weekday"] for row in strength_days(blocked)]
    assert any("Friday is a preferred lifting day" in note and "day before" in note for note in blocked["strengthPlan"]["notes"])


def test_block_weeks_are_calendar_based_and_progress_then_ease():
    assert block_week(BLOCK_EPOCH) == 1
    assert [block_week(BLOCK_EPOCH + timedelta(weeks=n)) for n in range(9)] == [1, 2, 3, 4, 1, 2, 3, 4, 1]
    # Any day's place in the block depends only on its Monday.
    assert block_week(date(2026, 11, 2)) == 1 and block_week(date(2026, 11, 9)) == 2
    sets = {}
    for offset in range(4):
        result = plan(as_of=date(2026, 11, 2) + timedelta(weeks=offset))
        info = result["strengthPlan"]
        lower = next(row["sessions"][0] for row in strength_days(result) if row["sessions"][0]["template"] == "lower")
        sets[info["blockWeek"]] = lower["exercises"][0]["sets"]
        assert info["phaseLabel"].startswith(f"Week {info['blockWeek']} of 4")
        if info["blockWeek"] == 4:
            assert info["phase"] == "easier" and "4 good reps" in lower["exercises"][0]["effort"]
    assert sets == {1: 2, 2: 3, 3: 3, 4: 2}


def test_third_session_is_light_and_only_in_build_weeks():
    week1 = plan(strength_sessions=3)
    assert sorted(row["sessions"][0]["template"] for row in strength_days(week1)) == ["light", "lower", "single"]
    light = next(row["sessions"][0] for row in strength_days(week1) if row["sessions"][0]["template"] == "light")
    assert light["durationMinutes"] <= 25
    easier = plan(as_of=date(2026, 11, 23), strength_sessions=3)
    assert easier["strengthPlan"]["phase"] == "easier"
    assert len(strength_days(easier)) == 2


def test_race_week_taper_and_post_race_lifting():
    monday = date(2026, 11, 2)
    assert strength_phase(monday, race_date=monday + timedelta(days=6)) == "race-week"
    assert strength_phase(monday, race_date=monday + timedelta(days=10)) == "taper"
    assert strength_phase(monday, race_date=monday - timedelta(days=1)) == "post-race"
    assert strength_phase(monday, race_date=monday + timedelta(days=40)) == "build"
    assert strength_phase(monday, week_feel="recovery", race_date=monday + timedelta(days=10)) == "light"
    for race_offset in range(7):
        race = monday + timedelta(days=race_offset)
        result = plan(race_date=race)
        assert result["strengthPlan"]["phase"] == "race-week"
        assert len(strength_days(result)) <= 1
        for row in strength_days(result):
            session, day = row["sessions"][-1], date.fromisoformat(row["date"])
            assert session["template"] == "light"
            assert all(e["sets"] == 1 for e in session["exercises"])
            assert (race - day).days >= 4 or (day - race).days > 3
    race = monday + timedelta(days=9)
    taper = plan(race_date=race, strength_sessions=3)
    assert taper["strengthPlan"]["phase"] == "taper" and 1 <= len(strength_days(taper)) <= 2
    for row in strength_days(taper):
        session = row["sessions"][-1]
        if (race - date.fromisoformat(row["date"])).days < 7:
            assert session["template"] == "light", "no heavy leg day in the final week"
        assert all(e["sets"] <= 2 for e in session["exercises"])
    after = plan(race_date=monday - timedelta(days=1))
    assert len(strength_days(after)) == 1 and strength_days(after)[0]["sessions"][0]["template"] == "light"


def test_gym_option_saves_and_reaches_the_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("K_SERVICE", raising=False)
    store = JsonStore(tmp_path / "synthetic.json", sample=True, base_payload={"asOf": "2026-11-02"})
    preferences = PlanPreferences(strengthSessions=2, strengthEquipment="gym", strengthDays=["Wednesday"]).model_dump()
    with TestClient(create_app(store)) as client:
        saved = client.post("/api/plan", json=preferences)
        assert saved.status_code == 200
        body = saved.json()
        assert body["preferences"]["strengthEquipment"] == "gym"
        assert body["preferences"]["strengthDays"] == ["Wednesday"]
        assert body["strengthPlan"]["equipment"] == "gym"
        assert body["strengthPlan"]["phase"] in {"build", "easier", "taper", "race-week", "post-race", "light", "paused"}
        bad = client.post("/api/plan", json={**preferences, "strengthDays": ["Wednesday"], "fullRestDays": ["Wednesday"]})
        assert bad.status_code == 422
        assert client.get("/api/plan").json()["preferences"] == body["preferences"]


def test_gym_bodyweight_and_dumbbell_sessions_name_different_lifts():
    names = {kit: [e["name"] for e in strength_workout(0, kit, False)["exercises"]] for kit in ("gym", "dumbbells", "bodyweight")}
    assert names["gym"][0] == "Barbell back squat" and "Romanian deadlift (barbell)" in names["gym"]
    assert names["dumbbells"][0] == "Goblet squat"
    assert names["bodyweight"][0].startswith("Slow bodyweight squat")
    single = [e["name"].lower() for e in strength_workout(1, "gym", False)["exercises"]]
    assert any("cable" in n or "pulldown" in n for n in single)
    lower = [e["name"] for e in strength_workout(0, "gym", False)["exercises"]]
    assert any("Standing calf" in n for n in lower) and any("Seated calf" in n for n in lower)
    result = plan(strength_equipment="gym")
    assert any(e["name"] == "Barbell back squat" for row in strength_days(result) for e in row["sessions"][0]["exercises"])
    # No kilogram or pound loads: the athlete picks the weight from the effort cue.
    text = str(strength_workout(0, "gym", False)) + str(strength_workout(1, "dumbbells", False))
    for unit in (" kg", " lb", "pounds", "kilograms", "% of"):
        assert unit not in text


def test_old_saved_preferences_still_validate_and_behave():
    legacy = {"mileageMiles": None, "weekFeel": "normal", "availableDays": ["Tuesday", "Saturday"], "doubleDays": [], "note": ""}
    assert PlanPreferences.model_validate(legacy).strengthSessions == 0
    assert PlanPreferences.model_validate(legacy).strengthDays == []
    for sessions, kit in ((1, "bodyweight"), (2, "dumbbells")):
        old = PlanPreferences.model_validate({**legacy, "strengthSessions": sessions, "strengthEquipment": kit})
        assert old.strengthDays == []
        assert len(strength_days(plan(strength_sessions=sessions, strength_equipment=kit))) == sessions
    assert PlanPreferences(strengthSessions=3, strengthEquipment="gym", strengthDays=["Tuesday", "Friday"]).strengthSessions == 3
    # A brand-new profile stays off: nothing changes until the athlete turns it on.
    assert PlanPreferences().strengthSessions == 0


def test_strength_off_and_paused_weeks_explain_themselves():
    off = plan(strength_sessions=0)
    assert off["strengthPlan"]["phase"] == "off"
    assert "off" in off["strengthPlan"]["notes"][0].lower()
    paused = plan(recovery={"easeOff": True, "lowDays": 3, "daysRead": 7})
    assert paused["strengthPlan"]["phase"] == "paused" and strength_days(paused) == []


def test_today_dek_mentions_a_lift_after_todays_run():
    for day in range(7):
        result = marathon_week(as_of=date(2026, 11, 2) + timedelta(days=day))
        today = result["today"]
        if today["sessions"][0]["sport"] == "running" and any(s["sport"] == "strength" for s in today["sessions"][1:]):
            assert "Lift after the run" in result["dek"]
            return
    raise AssertionError("expected a run-then-lift day in the six-day week")


def test_blocks_count_back_from_an_upcoming_race():
    race = date(2027, 4, 11)  # a Sunday
    race_monday = date(2027, 4, 5)
    weeks = {n: block_week(race_monday - timedelta(weeks=n), race) for n in range(3, 12)}
    # The heaviest week is the last one before the taper; easier weeks fall every four weeks before that.
    assert weeks == {3: 3, 4: 2, 5: 1, 6: 4, 7: 3, 8: 2, 9: 1, 10: 4, 11: 3}
    # Inside the taper and race week the phase, not the block, decides the session.
    assert strength_phase(race_monday, race_date=race) == "race-week"
    assert strength_phase(race_monday - timedelta(weeks=1), race_date=race) == "taper"
    assert strength_phase(race_monday - timedelta(weeks=2), race_date=race) == "taper"
    assert strength_phase(race_monday - timedelta(weeks=3), race_date=race) == "build"
    assert strength_phase(race_monday - timedelta(weeks=6), race_date=race) == "easier"
    # The same Monday without a race, or with the race already run, falls back to the calendar.
    monday = race_monday - timedelta(weeks=6)
    assert block_week(monday) == block_week(monday, date(2026, 1, 1))


def test_a_run_counts_as_long_from_thirteen_miles():
    from app.domain import strength
    assert strength.LONG_RUN_MILES == 13

    def day(miles, title="Easy aerobic"):
        return {"date": "2026-11-12", "sessions": [{"sport": "running", "title": title, "distanceMeters": miles * 1609.344}]}
    assert not strength._is_long(day(11)) and not strength._is_hard(day(11), set())
    assert strength._is_long(day(13)) and strength._is_hard(day(13), set())
    assert strength._is_long(day(9, "Long run"))
    assert not strength._is_long(day(14, "Threshold reps")) and strength._is_hard(day(14, "Threshold reps"), set())
