"""What a session's own page says: only what is about that session, in words that fit its sport."""
from datetime import date, timedelta

import pytest

from app.domain.weather import weather_sentence
from app.garmin.map import RECORDING_VERSION
from app.services.views import activity_view
from app.store.memory import Snapshot

DAY = date(2026, 3, 1)


def session(ident, sport, day=DAY, **more):
    return {"id": ident, "garminId": 7, "sport": sport, "date": day.isoformat(), "name": ident, "distanceMeters": 10000, "durationSeconds": 3000,
            "pacePerKmSeconds": 300, "avgHr": 145, "startLat": 10.0, "startLon": 20.0, **more}


def page(ident, *sessions):
    usual = [session(f"usual-{index}", "running", DAY - timedelta(days=index + 1), pacePerKmSeconds=300 + index % 6 * 5, avgHr=150 - index % 6 * 1.75) for index in range(24)]
    return activity_view(Snapshot({"asOf": DAY.isoformat(), "activities": [*usual, *sessions]}, sample=False), ident)["activity"]


def test_a_note_about_a_run_stays_off_the_surf_of_the_same_day():
    hard = session("hard-run", "running", distanceMeters=12000, pacePerKmSeconds=340, avgHr=186)
    surf = session("surf", "other", distanceMeters=2494, durationSeconds=3116, pacePerKmSeconds=1249, avgHr=109)
    assert [flag["metric"] for flag in page("hard-run", hard, surf)["flags"]] == ["hr_pace_ratio"]
    shown = page("surf", hard, surf)
    assert shown["flags"] == []
    # And a surf has no pace per mile worth a sentence.
    assert shown["highlight"] == "" and page("hard-run", hard, surf)["highlight"].startswith("Heart rate 186 at ")


@pytest.mark.parametrize("more, note", [
    ({}, "No map yet. It should come with one of the next syncs."),
    # Settled by an earlier version, which knew fewer ways to find a route.
    ({"recordingRead": RECORDING_VERSION - 1, "recordingTries": 1}, "No map yet. It should come with one of the next syncs."),
    ({"recordingTries": 3, "recordingAnswer": "Garmin answered with error 404."}, "No map yet. Garmin answered with error 404. The app asks again with the next syncs."),
    ({"recordingRead": RECORDING_VERSION, "recordingAnswer": "Garmin’s recording of it has no route."}, "No map. Garmin’s recording of it has no route."),
    ({"recordingRead": RECORDING_VERSION}, "No map. Garmin has no route for this session."),
    ({"polyline": [[0, 0], [9, 9]]}, None), ({"startLat": None, "startLon": None}, None), ({"garminId": None}, None), ({"distanceMeters": 0}, None),
])
def test_a_session_outdoors_says_why_it_has_no_map(more, note):
    assert page("surf", session("surf", "other", **more))["routeNote"] == note


def test_the_weather_is_one_plain_sentence():
    sampled = {"sampledAtUtc": "2026-12-31T14:00:00Z"}
    assert weather_sentence(None, None, 22.4, 9, sampled) == "22°C and dry when you started. It’s Open-Meteo’s estimate for that hour."
    assert weather_sentence(300, 300, 12, None) == "12°C when you started. Not enough to slow you down."
    hot = weather_sentence(300, 285, 31, 23)
    assert hot == "31°C and humid when you started. That cost you about 24 seconds a mile: your 8:03 is worth about 7:39 in cool air."
    assert weather_sentence(None, None, None, None, lookup={"status": "missing-location"}) == "No weather here, because Garmin didn’t say where this started."
    for text in (hot, weather_sentence(None, None, 22.4, 9, sampled)):
        assert not any(odd in text for odd in ("UTC", "T14:00", "threshold", "GPS"))
