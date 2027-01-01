"""Training load, weather-adjusted pace, outliers and the other training rules."""

from datetime import date

from app.domain.athlete import bq_cutoff_seconds, bq_target_seconds, default_athlete
from app.domain.format import fmt_clock, parse_hms
from app.domain.load import acwr_zone, compute_pmc, tsb_zone
from app.domain.outliers import detect_outliers
from app.domain.weather import adjust_pace, dew_point_c


def test_new_profile_has_no_personal_or_invented_targets():
    athlete = default_athlete()
    assert athlete["name"] == ""
    for key in ("currentAge", "goalMarathonSeconds", "prMarathonSeconds", "prHalfSeconds", "bqCutoffBufferSeconds"):
        assert athlete[key] is None
    assert athlete["bqTargets"] == {}
    assert athlete["races"] == []
    assert athlete["forecastLocationMode"] == "disabled"
    assert bq_target_seconds(athlete) is None
    assert bq_cutoff_seconds(athlete) is None
    athlete.update(currentAge=42, bqTargets={"40-44": 12600}, bqCutoffBufferSeconds=300)
    assert bq_target_seconds(athlete) == 12600
    assert bq_cutoff_seconds(athlete) == 12300
    assert default_athlete()["bqTargets"] == {}
    assert fmt_clock(14400) == "4:00:00"


def test_weather_adjustment_matches_the_old_rule():
    # 11 degrees over 15 C at 0.6% each, then dew 2 degrees over 16 C at 0.3%.
    pace = 340
    adjusted = adjust_pace(pace, 26, 18)
    factor = (1 + 0.006 * 11) * (1 + 0.003 * 2)
    assert adjusted == round(pace / factor, 1)
    assert adjust_pace(300, 10, 8) == 300
    assert dew_point_c(20, 60) is not None


def test_pmc_tsb_is_ctl_minus_atl_and_zones_match():
    from datetime import timedelta

    start = date(2026, 1, 1)
    series_in = []
    for offset in range(40):
        load = 140 if offset >= 35 else 60
        series_in.append(((start + timedelta(days=offset)).isoformat(), load))
    rows = compute_pmc(series_in, seed_ctl=60, seed_atl=60)
    assert rows[-1]["tsb"] == round(rows[-1]["ctl"] - rows[-1]["atl"], 2)
    assert rows[-1]["atl"] > rows[30]["atl"]
    assert tsb_zone(-31) == "overreached"
    assert tsb_zone(-12) == "build"
    assert tsb_zone(0) == "peak"
    assert tsb_zone(8) == "detraining"
    assert acwr_zone(0.7) == "under"
    assert acwr_zone(1.1) == "optimal"
    assert acwr_zone(1.4) == "elevated"
    assert acwr_zone(1.6) == "danger"
    assert parse_hms("4:00:00") == 14400


def test_health_payloads_map_without_calling_garmin():
    from app.garmin.map import map_body_battery_report, map_fitness_age, map_hydration, map_spo2, map_wellness

    day = map_wellness(
        {
            "calendarDate": "2026-11-06",
            "restingHeartRate": 47,
            "minHeartRate": 44,
            "maxHeartRate": 160,
            "averageStressLevel": 24,
            "bodyBatteryChargedValue": 50,
            "bodyBatteryDrainedValue": 70,
            "bodyBatteryMostRecentValue": 41,
            "bodyBatteryEndOfDayValue": 38,
            "totalSteps": 9000,
        },
        {"lastNightAvg": 68, "weeklyAvg": 66, "status": "BALANCED"},
    )
    assert day["hrv"] == 68
    assert day["hrvWeeklyAvg"] == 66
    assert day["bodyBatteryEnd"] == 38
    assert day["bodyBatteryCharged"] == 50
    report = map_body_battery_report(
        {"calendarDate": "2026-11-05", "charged": 40, "drained": 55, "bodyBatteryValuesArray": [[1, 80], [2, 44]]}
    )
    assert report["bodyBatteryEnd"] == 44
    assert map_spo2({"calendarDate": "2026-11-06", "averageSpO2": 97, "lowestSpO2": 92})["spo2Low"] == 92
    assert map_hydration({"calendarDate": "2026-11-06", "valueInML": 2400, "goalInML": 2800})["hydrationMl"] == 2400
    assert map_fitness_age({"calendarDate": "2026-11-06", "fitnessAge": 31.2, "chronologicalAge": 34})["fitnessAge"] == 31.2


def test_resting_hr_spike_and_expensive_run():
    wellness = [{"date": f"2026-01-{day:02d}", "restingHeartRate": 46} for day in range(1, 15)]
    wellness.append({"date": "2026-01-15", "restingHeartRate": 58})
    activities = []
    for index in range(24):
        pace = 300 + (index % 6) * 5
        activities.append(
            {
                "id": f"r{index}",
                "sport": "running",
                "date": f"2026-02-{index+1:02d}",
                "name": "Easy aerobic",
                "distanceMeters": 10000,
                "pacePerKmSeconds": pace,
                "avgHr": 150 - (pace - 300) * 0.35,
            }
        )
    activities.append(
        {
            "id": "hot",
            "sport": "running",
            "date": "2026-03-01",
            "name": "Easy, warm air",
            "distanceMeters": 12000,
            "pacePerKmSeconds": 340,
            "avgHr": 172,
        }
    )
    flags = detect_outliers(activities, wellness, sleep=[], vo2=[], load_points=[])
    metrics = {flag["metric"] for flag in flags}
    assert "resting_hr_spike" in metrics
    assert "hr_pace_ratio" in metrics
