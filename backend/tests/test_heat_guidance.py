"""Forecast heat: best start, how hot the day gets, and what it costs in pace."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import forecast as forecast_service
from app.services import views
from app.store.memory import demo_store

ZONE = ZoneInfo("America/Sao_Paulo")
LOCATION = {"label": "Harbor City", "latitude": -23.5, "longitude": -46.6, "window": "morning", "earliestStart": "06:00"}


def hourly(day, temps, dew=20):
    """temps: {hour: (temperature, feels_like)} for one local day."""
    hours = sorted(temps)
    return {"timezone": "America/Sao_Paulo", "hourly": {
        "time": [datetime.combine(day, datetime.min.time()).replace(hour=hour, tzinfo=ZONE).timestamp() for hour in hours],
        "temperature_2m": [temps[h][0] for h in hours], "apparent_temperature": [temps[h][1] for h in hours],
        "dew_point_2m": [dew] * len(hours), "relative_humidity_2m": [60] * len(hours),
        "precipitation_probability": [0] * len(hours), "wind_speed_10m": [5] * len(hours),
        "weather_code": [0] * len(hours), "is_day": [1] * len(hours)}}


HOT = {6: (24, 26), 7: (25, 27), 9: (29, 32), 11: (32, 36), 15: (35, 39)}


@pytest.fixture()
def hot_forecast(monkeypatch):
    day = date.today() + timedelta(days=1)
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: hourly(day, HOT))
    forecast_service._CACHE.clear()
    yield day
    forecast_service._CACHE.clear()


def test_hot_day_suggests_the_coolest_start_and_reports_the_peak(hot_forecast):
    result = forecast_service.forecast(LOCATION, hot_forecast)
    day = result["days"][0]
    assert day["suggestedWindows"][0]["startLocal"][11:16] == "06:00"
    heat = day["heat"]
    assert heat["level"] == "hot"
    assert heat["highC"] == 35 and heat["highFeelsLikeC"] == 39 and heat["hottestHour"] == "15:00"
    # 24 C and dew point 20 C at the start: (1 + 0.006*9) * (1 + 0.003*4) = 6.7% slower.
    assert heat["startSlowdownPct"] == pytest.approx(6.7, abs=0.05)
    assert heat["peakSlowdownPct"] > heat["startSlowdownPct"] + 5
    assert "paceSlowdownPct" not in result


def test_no_safe_hour_is_called_extreme_not_given_a_start(monkeypatch):
    day = date.today() + timedelta(days=1)
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: hourly(day, {6: (33, 36), 9: (36, 40), 15: (39, 44)}))
    forecast_service._CACHE.clear()
    heat = forecast_service.forecast(LOCATION, day)["days"][0]
    assert heat["suggestedWindows"] == []
    assert heat["heat"]["level"] == "extreme" and heat["heat"]["startSlowdownPct"] is None
    forecast_service._CACHE.clear()


def test_mild_day_has_no_pace_cost(monkeypatch):
    day = date.today() + timedelta(days=1)
    monkeypatch.setattr(forecast_service, "_fetch", lambda *args: hourly(day, {7: (12, 12), 12: (15, 15)}, dew=8))
    forecast_service._CACHE.clear()
    heat = forecast_service.forecast(LOCATION, day)["days"][0]["heat"]
    assert heat["level"] == "mild" and heat["startSlowdownPct"] == 0
    forecast_service._CACHE.clear()


def test_pace_band_is_slowed_by_the_stated_percentage():
    assert views._heat_pace_label("8:17 to 8:43 /mi", 6.7) == "8:50 to 9:18 /mi"
    assert views._heat_pace_label("7:00 /mi", 10) == "7:42 /mi"
    assert views._heat_pace_label("8:17 to 8:43 /mi", 1.0) is None
    assert views._heat_pace_label(None, 8) is None
    assert views._heat_pace_label("No pace target", 8) is None


def test_plan_days_carry_weather_and_heat_paces(tmp_path, monkeypatch):
    app = create_app(demo_store(tmp_path / "data.json"))
    client = TestClient(app)
    today = date.fromisoformat(app.state.store.snapshot().as_of)
    monday = today - timedelta(days=today.weekday())

    def fake(location, day, sleep):
        rows = []
        for offset in range(7):
            target = (monday + timedelta(days=offset)).isoformat()
            best = {"startLocal": f"{target}T06:00-03:00", "endLocal": f"{target}T07:00-03:00", "temperatureC": 24, "feelsLikeC": 26,
                    "dewPointC": 20, "precipProbabilityPct": 0, "rationale": "x"}
            hours = [{"hour": "06:00", "temperatureC": 24, "feelsLikeC": 26, "dewPointC": 20}, {"hour": "15:00", "temperatureC": 35, "feelsLikeC": 39, "dewPointC": 20}]
            rows.append({"date": target, "suggestedWindows": [best], "heat": forecast_service.heat_outlook(best, hours), "message": "m"})
        return {"status": "available", "days": rows, "locationLabel": "Harbor City", "timezone": "America/Sao_Paulo", "message": "m"}
    monkeypatch.setattr(views, "forecast", fake)

    plan = client.get("/api/plan").json()
    upcoming = [d for d in plan["days"] if d["relation"] != "past"]
    assert upcoming and all(d["weather"]["start"] == "06:00" and d["weather"]["level"] == "hot" for d in upcoming)
    assert all("weather" not in d for d in plan["days"] if d["relation"] == "past")
    assert "before the heat builds" in upcoming[0]["weather"]["advice"]
    paced = [s for d in upcoming for s in d["sessions"] if s["sport"] == "running" and s["status"] == "planned" and s.get("paceLabel") and ":" in s["paceLabel"]]
    assert paced and all(s["heatPaceLabel"] != s["paceLabel"] for s in paced)
    assert plan["weatherSummary"]["level"] == "hot" and "39 °C (102 °F)" in plan["weatherSummary"]["text"]
    assert plan["weatherPaceGuidance"] is None

    weather = client.get("/api/weather").json()
    assert weather["status"] == "available" and weather["today"]["start"] == "06:00"
    assert "no-store" in client.get("/api/weather").headers["cache-control"]


def test_weather_without_a_location_says_so_and_adjusts_nothing(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "data.json")))
    weather = client.get("/api/weather").json()
    assert weather["status"] in {"not-configured", "location-needed"} and weather["today"] is None
    plan = client.get("/api/plan").json()
    assert all("weather" not in d for d in plan["days"])
    assert all("heatPaceLabel" not in s for d in plan["days"] for s in d["sessions"])
