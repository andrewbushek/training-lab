"""The ground a race covers: reading heights, whose course is used, and what leaves the app."""
from __future__ import annotations

import json
from datetime import date, timedelta
from math import cos, pi

import pytest
from pydantic import ValidationError

from app.domain import course
from app.domain.profile import SettingsPatch
from app.domain.season import SeasonDraft, build_record
from app.services.coach import build_context, build_season_context
from app.services.views import plan_view, season_inputs, today_view
from app.store.memory import Snapshot

AS_OF = date(2026, 12, 7)
MARATHON = 42.195


def ground(*legs: tuple[float, float], start: float = 5.0) -> list[float]:
    """Heights every 100 m from (km, meters up or down) legs."""
    heights = [start]
    for km, change in legs:
        steps = round(km * 10)
        heights += [heights[-1] + change * i / steps for i in range(1, steps + 1)]
    return heights


def saved(*legs: tuple[float, float]) -> dict:
    """The same ground as the browser saves it: heights, and the distance they cover."""
    return {"distanceKm": round(sum(km for km, _ in legs), 2), "heightsM": ground(*legs)}


def runner(races: list[dict], climb_per_run: float | None = 60.0, runs: int = 12) -> Snapshot:
    activities = [{"id": f"r{i}", "sport": "running", "date": (AS_OF - timedelta(days=2 * i)).isoformat(), "distanceMeters": 10000,
                   "durationSeconds": 3000, "elevationGain": climb_per_run} for i in range(runs)]
    return Snapshot({"asOf": AS_OF.isoformat(), "activities": activities, "sleep": [], "wellness": [],
                     "athlete": {"races": races, "primaryRaceId": races[0]["id"] if races else None, "goalMarathonSeconds": 12000}}, sample=False)


def test_a_flat_course_with_one_bridge_names_the_bridge_and_stays_flat():
    heights = ground((19, 0), (0.6, 14), (0.6, -14), (21.8, 0))
    read = course.read(heights, 42.0)
    assert read["kind"] == "flat" and read["climbM"] == pytest.approx(14, abs=0.2) and read["descentM"] == pytest.approx(14, abs=0.2)
    [bridge] = read["climbs"]
    assert bridge["fromKm"] == pytest.approx(19, abs=0.15) and bridge["km"] == pytest.approx(0.6, abs=0.15)
    assert bridge["climbM"] == pytest.approx(14, abs=0.5) and bridge["gradePct"] == pytest.approx(2.3, abs=0.4)
    assert read["highM"] == pytest.approx(19) and read["highKm"] == pytest.approx(19.6, abs=0.1)


def test_map_noise_is_not_climbing():
    wobble = [10 + (0.9 if i % 2 else -0.9) for i in range(400)]
    read = course.read(wobble, MARATHON)
    assert read["climbM"] < 2 and read["climbs"] == [] and read["kind"] == "flat"


def test_climb_and_descent_always_add_up_to_the_change_in_height():
    for heights in (ground((3, 40), (2, -10), (5, 25)), ground((10, -80), (1, 9)), [50 + 30 * cos(i / 9) + i / 20 for i in range(300)]):
        read = course.read(heights, 10)
        assert read["climbM"] - read["descentM"] == pytest.approx(heights[-1] - heights[0], abs=0.2)


def test_rolling_and_hilly_follow_the_climb_per_km():
    waves = lambda up: ground(*[(0.5, up), (0.5, -up)] * 10)
    assert course.read(waves(3), 10)["kind"] == "flat"
    assert course.read(waves(5), 10)["kind"] == "rolling"
    assert course.read(waves(9), 10)["kind"] == "hilly"


def test_a_climb_starts_where_the_road_steepens_and_only_the_biggest_are_named():
    # A long drag too gentle to feel, then the real climb at 8 km.
    [climb] = course.read(ground((8, 20), (0.5, 15), (1.5, -5)), 10)["climbs"]
    assert climb["fromKm"] == pytest.approx(8, abs=0.15) and climb["climbM"] == pytest.approx(15, abs=1)
    many = course.read(ground(*[leg for up in range(8, 18) for leg in ((0.4, up), (0.6, -up))]), 10)["climbs"]
    assert len(many) == course.MAX_CLIMBS and min(row["climbM"] for row in many) >= 11.5
    assert [row["fromKm"] for row in many] == sorted(row["fromKm"] for row in many)


def test_a_hill_with_small_dips_is_one_climb_and_two_hills_stay_two():
    [hill] = course.read(ground((10, 0), (0.6, 9), (0.2, -2), (0.7, 10), (1, -17), (10, 0)), 22.5)["climbs"]
    assert hill["fromKm"] == pytest.approx(10, abs=0.15) and hill["km"] == pytest.approx(1.5, abs=0.15) and hill["climbM"] == pytest.approx(17, abs=0.5)
    two = course.read(ground((10, 0), (0.6, 12), (0.4, -8), (0.6, 12), (1, -16), (10, 0)), 22.6)["climbs"]
    assert [row["climbM"] for row in two] == [pytest.approx(12, abs=0.5)] * 2
    # A long hill counts even when it is gentle. A long drag nobody would feel does not.
    [gentle] = course.read(ground((10, 0), (2.2, 17), (2.2, -17), (6, 0)), 20.4)["climbs"]
    assert gentle["climbM"] == pytest.approx(17, abs=0.5) and gentle["gradePct"] == pytest.approx(0.8, abs=0.1)
    assert course.read(ground((10, 25), (10, -25)), 20)["climbs"] == []


def test_known_courses_match_by_name_and_distance_and_the_athletes_file_wins(monkeypatch):
    monkeypatch.setattr(course, "KNOWN", [{"named": "harbor city", "notNamed": ["trail"], "distanceKm": MARATHON,
                                           "source": {"label": "Race map", "year": 2026, "loops": 2}, "heightsM": ground((20, 0), (0.5, 12), (21.7, 0))}])
    race = {"id": "a", "name": "The Harbor-City Marathon 2027", "distanceKm": MARATHON, "sport": "running"}
    assert course.course_view(race)["source"] == {"own": False, "label": "Race map", "year": 2026, "loops": 2}
    assert course.course_for_coach(race)["loops"] == 2
    for other in ({"name": "Harbor City Trail Marathon"}, {"distanceKm": 21.0975}, {"name": "Harbor Marathon"}, {"sport": "triathlon"}):
        assert course.course_view({**race, **other}) is None
    own = course.course_view({**race, "course": saved((40, 0), (2, 100))})
    assert own["source"] == {"own": True} and own["climbM"] == pytest.approx(100, abs=0.5)


def test_every_course_that_ships_with_the_app_is_complete_and_public():
    for known in course.KNOWN:
        SettingsPatch.model_validate({"races": [{"id": "x", "name": known["named"], "date": "2027-01-01", "distanceKm": known["distanceKm"],
                                                 "course": {"distanceKm": known["distanceKm"], "heightsM": known["heightsM"]}}]})
        assert known["source"]["label"] and known["source"]["url"].startswith("https://") and known["source"]["year"] >= 2026
        assert set(known) <= {"named", "notNamed", "distanceKm", "source", "heightsM"}


def test_the_races_page_gets_the_reading_and_the_athletes_usual_climb():
    legs = [{"sport": "swimming", "distanceKm": 1.9}, {"sport": "cycling", "distanceKm": 90, "course": saved((45, 500), (45, -500))}]
    board = today_view(runner([
        {"id": "a", "name": "Spring", "date": "2027-04-18", "distanceKm": MARATHON, "goalSeconds": 11400, "course": saved((20, 0), (0.6, 15), (21.4, -15))},
        {"id": "b", "name": "Summer", "date": "2027-06-18", "sport": "triathlon", "distanceKm": 113, "legs": legs},
        {"id": "c", "name": "Autumn", "date": "2027-09-18", "distanceKm": 10}]))["raceBoard"]
    marathon, triathlon, short = board["races"]
    assert marathon["course"]["kind"] == "flat" and len(marathon["course"]["heightsM"]) == course.DRAWN
    assert max(marathon["course"]["heightsM"]) == pytest.approx(20, abs=1)
    assert triathlon["course"] is None and triathlon["legs"][0]["course"] is None and triathlon["legs"][1]["course"]["kind"] == "rolling"
    assert short["course"] is None and board["trainingClimbPerKm"] == 6.0


def test_usual_climb_needs_enough_recorded_runs():
    assert today_view(runner([], runs=4))["raceBoard"]["trainingClimbPerKm"] is None
    assert today_view(runner([], climb_per_run=None))["raceBoard"]["trainingClimbPerKm"] is None
    old = [{"sport": "running", "date": (AS_OF - timedelta(days=90)).isoformat(), "distanceMeters": 10000, "elevationGain": 300}] * 9
    assert course.training_climb(old, AS_OF) is None


RACE = {"id": "a", "name": "Harbor City Marathon", "date": "2027-04-18", "sport": "running", "distanceKm": MARATHON, "goalSeconds": 11400,
        "course": saved((30, 0), (0.8, 18), (11.4, -18))}


def test_coach_gets_the_ground_as_numbers_and_never_the_races_name():
    snapshot = runner([RACE])
    for race in (build_context(snapshot)["primaryRace"], build_season_context(season_inputs(snapshot))["race"]):
        ground_read = race["course"]
        assert ground_read["kind"] == "flat" and ground_read["climbFt"] == pytest.approx(59, abs=2)
        assert ground_read["climbs"][0]["startMile"] == pytest.approx(18.6, abs=0.2) and ground_read["trainingClimbFtPerMile"] == pytest.approx(31.7, abs=0.1)
        assert "heightsM" not in ground_read and set(ground_read) <= {
            "kind", "climbFt", "descentFt", "climbFtPerMile", "highPointMile", "climbs", "loops", "trainingClimbFtPerMile", "note"}
    everything = json.dumps([build_context(snapshot), build_season_context(season_inputs(snapshot))]).lower()
    assert "harbor" not in everything and "heightsm" not in everything


def test_coach_reads_the_race_the_plan_builds_toward_even_when_none_is_chosen():
    snapshot = runner([RACE, {**RACE, "id": "later", "date": "2027-10-03", "goalSeconds": 9999}])
    snapshot.athlete["primaryRaceId"] = None
    assert build_context(snapshot)["primaryRace"]["goalSeconds"] == 11400


def test_coach_gets_a_triathlons_bike_and_run_courses_by_leg():
    legs = [{"sport": "swimming", "distanceKm": 1.9}, {"sport": "cycling", "distanceKm": 90, "course": saved((45, 500), (45, -500))},
            {"sport": "running", "distanceKm": 21.1}]
    race = build_context(runner([{"id": "t", "name": "Harbor Triathlon", "date": "2027-06-18", "sport": "triathlon", "distanceKm": 113, "legs": legs}]))["primaryRace"]
    assert "course" not in race and [leg["sport"] for leg in race["legs"]] == ["cycling"] and race["legs"][0]["course"]["kind"] == "rolling"


def test_without_a_course_coach_is_told_nothing_about_the_ground():
    snapshot = runner([{**RACE, "course": None}])
    assert "course" not in build_context(snapshot)["primaryRace"] and "course" not in build_season_context(season_inputs(snapshot))["race"]


def test_a_plan_written_before_the_course_was_known_says_so():
    snapshot = runner([RACE])
    inputs = season_inputs(snapshot)
    draft = SeasonDraft.model_validate({"summary": "s", "goalRead": "g", "weeks": [
        {"weekStart": monday.isoformat(), "phase": "build", "miles": 20, "longRunMiles": 8} for monday in inputs["mondays"]]})
    written = {"draft": draft, "mondays": inputs["mondays"], "basis": inputs["basis"], "race": inputs["race"], "as_of": AS_OF, "created_at": "2026-12-07T00:00:00Z"}
    snapshot.season = build_record(**written)
    assert plan_view(snapshot)["season"]["courseIsNew"] is True
    snapshot.season = build_record(**written, course=inputs["course"])
    assert plan_view(snapshot)["season"]["courseIsNew"] is False
    assert "course" not in plan_view(snapshot)["primaryRace"]


def test_saved_courses_hold_only_heights_and_stay_within_bounds():
    race = {"id": "a", "name": "R", "date": "2027-04-18", "distanceKm": 10}
    ok = {"distanceKm": 10, "heightsM": [1.0] * 50}
    assert SettingsPatch.model_validate({"races": [{**race, "course": ok}]}).model_dump(exclude_unset=True, mode="json")["races"][0]["course"] == ok
    for bad in ({"heightsM": [1.0] * 19}, {"heightsM": [1.0] * 401}, {"heightsM": [float("nan")] * 30}, {"heightsM": [99999.0] * 30},
                {"startLat": -34.6}, {"distanceKm": 0}):
        with pytest.raises(ValidationError):
            SettingsPatch.model_validate({"races": [{**race, "course": {**ok, **bad}}]})


def test_a_saved_course_stops_counting_when_the_race_changes_distance_or_sport():
    race = {"id": "a", "name": "R", "date": "2027-04-18", "distanceKm": 42.195, "course": saved((40, 0), (2.6, 50))}
    assert course.course_view(race)["kind"] == "flat"
    assert course.course_view({**race, "distanceKm": 21.0975}) is None
    assert course.course_view({**race, "sport": "triathlon", "legs": []}) is None
    assert course.course_view({**race, "distanceKm": 0}) is None
