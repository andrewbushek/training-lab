"""Area photos: matched by place, never by guesswork. Every area here is made up."""
from datetime import date

import pytest

from app.domain import scenery
from app.domain.scenery import activity_scene, day_scene, photo_file, race_board, race_scene, start_point

OLD_HARBOR, MILL_PARK = (10.0, 20.0), (10.045, 20.0092)
NEIGHBORHOODS = (
    {"id": "old-harbor", "name": "Old Harbor", "lat": OLD_HARBOR[0], "lon": OLD_HARBOR[1], "radiusKm": 1.8},
    {"id": "mill-park", "name": "Mill Park", "lat": MILL_PARK[0], "lon": MILL_PARK[1], "radiusKm": 1.3},
)
CITIES = (
    {"id": "harbor-city", "name": "Harbor City", "lat": 10.0, "lon": 20.09, "radiusKm": 35},
    {"id": "north-bay", "name": "North Bay", "also": "Municipio São Tomé", "lat": 14.0, "lon": 21.0, "radiusKm": 35},
    {"id": "east-bank", "name": "East Bank", "lat": 40.0, "lon": -100.0, "radiusKm": 3.8},
)
PHOTOS = {
    "old-harbor": [{"id": "old-harbor-pier"}], "mill-park": [{"id": "mill-park-trees"}],
    "harbor-city": [{"id": "harbor-city-dawn"}, {"id": "harbor-city-dusk"}, {"id": "harbor-city-noon"}],
    "north-bay": [{"id": "north-bay-cliffs"}], "east-bank": [],
}


@pytest.fixture(autouse=True)
def made_up_places(monkeypatch):
    for name, value in (("NEIGHBORHOODS", NEIGHBORHOODS), ("CITIES", CITIES), ("PHOTOS", PHOTOS)):
        monkeypatch.setattr(scenery, name, value)


def run(start, *offsets, **values):
    """Offsets are meters east and north of the start."""
    return {"id": "synthetic", "startLat": start[0], "startLon": start[1], "polyline": [[0, 0], *map(list, offsets)], **values}


def test_a_run_shows_the_neighborhood_it_spent_the_most_time_in():
    assert activity_scene(run(OLD_HARBOR))["place"] == "Old Harbor"
    # Starts in Old Harbor, then loops around the park five kilometers north.
    loops = [(900 + 40 * step, 5000 + 30 * step) for step in range(10)]
    assert activity_scene(run(OLD_HARBOR, (300, 1000), (600, 2500), *loops))["id"] == "mill-park"


def test_passing_through_a_neighborhood_is_not_enough():
    away = [(9000 + 50 * step, 2000) for step in range(20)]
    assert activity_scene(run(OLD_HARBOR, *away))["id"] == "harbor-city"


def test_without_a_track_the_start_decides():
    assert activity_scene({"startLat": 14.03, "startLon": 21.01})["id"] == "north-bay"
    assert activity_scene({"startLat": MILL_PARK[0], "startLon": MILL_PARK[1], "polyline": "broken"})["id"] == "mill-park"


def test_a_recorded_route_is_placed_by_its_own_first_point():
    moved = {**run(MILL_PARK), "routeStart": list(OLD_HARBOR)}
    assert start_point(moved) == OLD_HARBOR and activity_scene(moved)["id"] == "old-harbor"
    assert activity_scene({"routeStart": list(OLD_HARBOR)})["id"] == "old-harbor"


def test_no_gps_or_an_unknown_area_has_no_photo():
    for lat, lon in ((None, None), (51.5, -0.1), (float("nan"), 0.0), (True, False), ("10.0", "20.0"), (91, 0)):
        assert activity_scene({"startLat": lat, "startLon": lon}) is None
    assert start_point({"startLat": 0, "startLon": 0}) == (0, 0)


def test_someone_without_any_places_yet_still_has_an_app(monkeypatch):
    for name, value in (("NEIGHBORHOODS", ()), ("CITIES", ()), ("PHOTOS", {})):
        monkeypatch.setattr(scenery, name, value)
    assert activity_scene(run(OLD_HARBOR)) is None and activity_scene({"name": "Harbor City Running"}) is None
    assert race_scene({"name": "Harbor City Marathon"}) is None and photo_file("harbor-city-dawn") is None
    assert race_board({"races": [{"id": "a", "date": "2027-02-01"}]}, [run(OLD_HARBOR)])["trainingScene"] is None


def test_without_a_location_only_a_city_in_the_name_counts():
    assert activity_scene({"name": "Municipio São Tomé Running"})["id"] == "north-bay"
    assert activity_scene({"name": "Harbor City Running"})["id"] == "harbor-city"
    assert activity_scene({"name": "Morning Running"}) is None and activity_scene({"name": None}) is None
    # A recorded start wins over the name.
    assert activity_scene({"name": "Harbor City Running", "startLat": 51.5, "startLon": -0.1}) is None


def test_photos_of_an_area_take_turns_and_a_run_keeps_its_own():
    place = CITIES[0]
    day = [{"id": str(hour), "date": "2026-12-31", "startedAtUtc": f"2026-12-31T{hour:02}:00:00Z", "startLat": place["lat"], "startLon": place["lon"]} for hour in (9, 10, 11)]
    before = {**day[0], "id": "before", "date": "2026-12-30", "startedAtUtc": "2026-12-30T09:00:00Z"}
    shown = [activity_scene(row, [*day, before])["photo"]["id"] for row in day]
    assert len(set(shown)) == 3 and activity_scene(before, [*day, before])["photo"]["id"] != shown[0]
    assert activity_scene(day[1], [*reversed(day)])["photo"]["id"] == shown[1]
    # A card for a day with nothing recorded gets that day's photo of the same area.
    scene = activity_scene(before, [before])
    assert day_scene(scene, date(2026, 12, 31)) == {**scene, "photo": activity_scene(day[0], day)["photo"]} and day_scene(None, date(2026, 12, 31)) is None


def test_races_match_only_a_city_in_their_name():
    assert race_scene({"name": "Maratón de HARBOR-CITY 2027"})["id"] == "harbor-city"
    assert race_scene({"name": "municipio sao tome half"})["id"] == "north-bay"
    # A city without photos yet still gives the race its place.
    assert race_scene({"name": "East Bank Marathon"}) == {"id": "east-bank", "place": "East Bank", "photo": None}
    assert race_scene({"name": "New East half"}) is None and race_scene({"name": "Eastbank half"}) is None


def test_a_city_does_not_claim_the_one_across_the_river():
    assert activity_scene(run((40.0, -99.965)))["id"] == "east-bank"
    assert activity_scene(run((40.0, -99.945))) is None


def test_board_orders_races_and_falls_back_to_latest_training_area():
    athlete = {"primaryRaceId": "b", "races": [
        {"id": "b", "name": "Later", "date": "2027-06-01"}, {"id": "a", "name": "Sooner", "date": "2027-02-01"}]}
    board = race_board(athlete, [
        {"date": "2026-10-01", "startLat": 10.0, "startLon": 20.2},
        {"date": "2026-12-01", "startLat": 14.03, "startLon": 21.01},
        {"date": "2026-12-02"},
    ])
    assert [race["id"] for race in board["races"]] == ["a", "b"]
    assert board["trainingScene"]["id"] == "north-bay"
    assert race_board({}, []) == {"races": [], "primaryRaceId": None, "trainingScene": None}
