"""Local-only Training Lab API with deterministic inputs and the real demo store.

From backend, run PYTHONPATH=. COACH_SCENARIO=on-plan python -B tests/coach_fixture.py
Use --check to verify the fixture through the routes without opening a port.
Freeze the browser to 2026-12-08T16:20:00Z, America/Los_Angeles.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 8, 8, 20, tzinfo=ZONE)
TODAY = NOW.date()
ORIGIN = "http://127.0.0.1:3208"
SCENARIOS = ("on-plan", "short-sleep", "missed", "stale")


def stamp(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZONE).astimezone(timezone.utc).isoformat()


def sample(scenario: str) -> dict:
    if scenario not in SCENARIOS:
        raise ValueError(f"COACH_SCENARIO must be one of {SCENARIOS}")
    stale = scenario == "stale"
    gap = scenario in ("missed", "stale")
    last = TODAY - timedelta(days=2 if stale else 0)
    activities, sleep, wellness = [], [], []
    for age in range(57, -1, -1):
        day = TODAY - timedelta(days=age)
        weekday = day.weekday()
        miles = (4, 5, 0, 5, 3, 12, 4)[weekday]
        if day > last:
            continue
        if miles and age and not (gap and age == 1):
            meters = round(miles * 1609.344)
            pace = (315, 271, 0, 315, 320, 313, 320)[weekday]
            activities.append({
                "id": f"sample-{day}", "date": day.isoformat(), "sport": "running",
                "name": {1: "Threshold reps", 5: "Long run"}.get(weekday, "Easy run"),
                "typeKey": "running", "startedAtUtc": stamp(day, 9),
                "distanceMeters": meters, "durationSeconds": round(meters * pace / 1000),
                "pacePerKmSeconds": pace, "avgHr": 161 if weekday == 1 else 139,
                "trainingLoad": round(miles * (17 if weekday == 1 else 11)),
                "trainingEffectLabel": "THRESHOLD" if weekday == 1 else "BASE",
            })
        short = age == 0 and scenario == "short-sleep"
        sleep.append({
            "date": day.isoformat(), "totalSleepSeconds": 17400 if short else 27000,
            "overallScore": 48 if short else 84, "sleepEndUtc": stamp(day, 8, 0 if age == 0 else 10),
        })
        wellness.append({
            "date": day.isoformat(), "bodyBatteryHigh": 46 if short else 82,
            "restingHeartRate": 51, "hrv": 58, "hrvWeeklyAvg": 58,
        })
    return {
        "asOf": TODAY.isoformat(), "activities": activities, "sleep": sleep, "wellness": wellness,
        "sync": {"finishedAt": stamp(last, 20) if stale else stamp(last, 8, 6),
                 "partial": False, "progress": {"coreComplete": True},
                 "window": {"start": (last - timedelta(days=6)).isoformat(), "end": last.isoformat()}},
        "athlete": {"name": "Sample runner", "timezone": ZONE.key, "goalMarathonSeconds": 11400,
                    "forecastLocationMode": "explicit", "forecastEarliestStart": "08:30",
                    "forecastLocation": {"latitude": 34, "longitude": -118, "label": "Sample location"}},
        # Keep the same planned distance on Tuesday even if Monday has no record.
        "planPreferences": {"mileageMiles": 29.6 if gap else 33.6, "fullRestDays": ["Wednesday"]},
    }


class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def hourly_forecast(location: dict, day: date) -> dict:
    """Replace the external forecast transport only. The app chooses its own run windows."""
    start = datetime(day.year, day.month, day.day, tzinfo=ZONE)
    hours = [start + timedelta(hours=i) for i in range(7 * 24)]
    return {"timezone": ZONE.key, "hourly": {
        "time": [int(t.timestamp()) for t in hours],
        "temperature_2m": [12] * len(hours), "apparent_temperature": [12] * len(hours),
        "wind_speed_10m": [4] * len(hours), "weather_code": [0] * len(hours),
        "is_day": [int(7 <= t.hour < 17) for t in hours],
        "precipitation_probability": [0] * len(hours),
    }}


def check(app, scenario: str) -> None:
    from fastapi.testclient import TestClient

    with TestClient(app, headers={"Origin": ORIGIN}) as client:
        def get(route):
            response = client.get("/api/" + route + ("&" if "?" in route else "?") + "clientTimezone=" + ZONE.key)
            response.raise_for_status()
            assert response.headers.get("access-control-allow-origin") == ORIGIN
            data = response.json()
            assert data["meta"]["sample"] and data["meta"]["mode"] == "demo"
            return data

        today = get("today")
        current = get("plan?week_offset=0")
        following = get("plan?week_offset=1")
        assert today["date"] == "2026-12-08"
        assert current["weekStart"] == "2026-12-07" and following["weekStart"] == "2026-12-14"
        assert len(current["days"]) == len(following["days"]) == 7
        mon, tue, wed, thu, fri, sat, sun = current["days"]
        assert today["session"]["title"] == tue["sessions"][0]["title"] == "Threshold reps"
        assert mon["sessions"][0]["status"] == ("unrecorded" if scenario in ("stale", "missed") else "done")
        assert wed["sessions"][0]["sport"] == "rest" and thu["sessions"][0]["title"] == "Easy aerobic"
        assert sat["sessions"][0]["title"] == "Long run"
        assert current["forecast"]["earliestStart"] == "08:55"
        assert tue["weather"]["start"] == thu["weather"]["start"] == "09:00"
        assert (today["sleep"]["date"] == today["date"]) == (scenario != "stale")
        assert (today["sleep"]["totalSleepSeconds"] < 21600) == (scenario == "short-sleep")
        age = NOW - datetime.fromisoformat(today["meta"]["lastSyncAt"])
        assert age == (timedelta(hours=36, minutes=20) if scenario == "stale" else timedelta(minutes=14))
        print(scenario, [(d["weekday"], s["title"], round(s["distanceMeters"] / 1609.344, 1))
                         for d in [*current["days"], following["days"][0]] for s in d["sessions"]])


def main():
    if os.getenv("K_SERVICE") or os.getenv("CLOUD_RUN_JOB"):
        raise SystemExit("This test fixture only runs locally.")
    scenario = os.getenv("COACH_SCENARIO", SCENARIOS[0])
    sys.dont_write_bytecode = True
    with TemporaryDirectory(prefix="lab-coach-") as tmp:
        # A fresh process + empty environment keeps all managed service settings out.
        env = {"LAB_ROOT": tmp, "CORS_ORIGINS": ORIGIN, "DATA_MODE": "demo", "SECRET_SOURCE": "env"}
        path = Path(tmp) / "fixtures" / "sample.json"
        path.parent.mkdir()
        path.write_text(json.dumps(sample(scenario)), encoding="utf-8")
        with patch.dict(os.environ, env, clear=True):
            import uvicorn
            from app import main as api
            from app.services import forecast
            with (patch.object(api, "request_clock", partial(api.request_clock, now=NOW)),
                  patch.object(forecast, "datetime", FixtureClock),
                  patch.object(forecast, "_fetch", hourly_forecast)):
                if not api.app.state.store.sample:
                    raise RuntimeError("Expected the demo store")
                if "--check" in sys.argv:
                    check(api.app, scenario)
                else:
                    uvicorn.run(api.app, host="127.0.0.1", port=8210, access_log=False)


if __name__ == "__main__":
    main()
