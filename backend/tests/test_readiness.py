"""The recovery read built from Body Battery peak, sleep score and HRV (no Garmin recovery score)."""

from datetime import date, timedelta

from app.domain.outliers import detect_outliers
from app.domain.plan import build_plan, pace_anchors
from app.domain.readiness import battery_peak, day_read, describe, week_read
from app.services.views import plan_view, recovery_view
from app.store.memory import Snapshot

AS_OF = date(2026, 11, 6)


def test_battery_peak_prefers_the_days_high_then_latest_then_end():
    assert battery_peak({"bodyBatteryHigh": 88, "bodyBatteryLatest": 30, "bodyBatteryEnd": 25}) == 88
    assert battery_peak({"bodyBatteryLatest": 61, "bodyBatteryEnd": 40}) == 61
    assert battery_peak({"bodyBatteryEnd": 40}) == 40
    assert battery_peak({}) is None and battery_peak(None) is None


def test_day_read_levels_and_thresholds():
    good = day_read({"overallScore": 84}, {"bodyBatteryHigh": 80, "hrv": 66, "hrvWeeklyAvg": 65})
    assert good["level"] == "good" and good["lowSignals"] == 0
    # One low signal alone never makes a low day.
    one_low = day_read({"overallScore": 52}, {"bodyBatteryHigh": 82, "hrv": 66, "hrvWeeklyAvg": 65})
    assert one_low["level"] == "steady"
    # Two low together do: Body Battery 50 or under, and HRV more than 10% under its average.
    low = day_read({"overallScore": 70}, {"bodyBatteryHigh": 50, "hrv": 55, "hrvWeeklyAvg": 65})
    assert low["level"] == "low" and low["lowSignals"] == 2
    # Edges: sleep 60 is fair not poor; Body Battery 51 is medium; HRV exactly 90% is not low.
    edge = day_read({"overallScore": 60}, {"bodyBatteryHigh": 51, "hrv": 58.5, "hrvWeeklyAvg": 65})
    assert edge["level"] == "steady" and edge["lowSignals"] == 0
    assert day_read({"overallScore": 81}, None)["level"] == "good"
    assert day_read({"overallScore": 40}, None)["level"] == "steady"
    assert day_read({}, {}) is None and day_read(None, None) is None


def test_describe_names_the_numbers():
    read = day_read({"overallScore": 77}, {"bodyBatteryHigh": 82, "hrv": 63, "hrvWeeklyAvg": 67})
    assert describe(read) == "Body Battery peaked at 82, sleep score 77, HRV 63 ms against a 7-day average of 67."
    assert describe(None) == ""


def rows(levels: list[str]):
    """Sleep and wellness rows for the days ending on AS_OF, oldest first."""
    shapes = {"low": (50, 40), "good": (85, 85), "steady": (72, 65)}
    sleep, wellness = [], []
    for offset, level in enumerate(reversed(levels)):
        day = (AS_OF - timedelta(days=offset)).isoformat()
        if level == "none":
            continue
        score, battery = shapes[level]
        sleep.append({"date": day, "overallScore": score})
        wellness.append({"date": day, "bodyBatteryHigh": battery})
    return sleep, wellness


def test_week_eases_off_on_three_low_days_with_enough_reads():
    week = week_read(*rows(["good", "low", "steady", "low", "good", "low", "good"]), AS_OF)
    assert week == {"daysRead": 7, "lowDays": 3, "lowDates": ["2026-11-01", "2026-11-03", "2026-11-05"],
                    "batteryPeakAverage": 62.9, "easeOff": True}
    assert not week_read(*rows(["good", "low", "steady", "low", "good", "good", "good"]), AS_OF)["easeOff"]
    # Missing days never count as low, and three reads are too few to act on.
    sparse = week_read(*rows(["none", "none", "none", "none", "low", "low", "low"]), AS_OF)
    assert sparse["lowDays"] == 3 and sparse["daysRead"] == 3 and not sparse["easeOff"]
    # Older days are outside the seven-day window.
    assert week_read(*rows(["low", "low", "low", "good", "good", "good", "good", "good", "good", "good"]), AS_OF)["lowDays"] == 0


def test_plan_eases_off_from_the_recovery_read_and_says_what_it_used():
    sleep, wellness = rows(["low", "low", "good", "good", "good", "good", "good"])
    snapshot = Snapshot({"asOf": AS_OF.isoformat(), "athlete": {"goalMarathonSeconds": 14400}, "activities": [], "sleep": sleep, "wellness": wellness}, sample=False)
    plan = plan_view(snapshot)
    assert plan["weekFeel"] == "normal" and plan["forcedNote"] is None  # two low days are not a pattern
    sleep, wellness = rows(["good", "good", "good", "good", "low", "low", "low"])
    snapshot = Snapshot({"asOf": AS_OF.isoformat(), "athlete": {"goalMarathonSeconds": 14400}, "activities": [], "sleep": sleep, "wellness": wellness}, sample=False)
    plan = plan_view(snapshot)
    assert plan["weekFeel"] == "recovery"
    assert "3 of the last 7 days" in plan["forcedNote"] and "Body Battery" in plan["forcedNote"]
    assert plan["basis"]["recoveryDays"] == 7 and plan["basis"]["recoveryLowDays"] == 3
    message = plan["basis"]["message"]
    assert "Body Battery" in message and "sleep score" in message and "HRV" in message
    assert "recovery score" not in message.lower()
    assert "your marathon goal pace" in plan["goalLine"] and "reps are on file" not in plan["goalLine"]


def test_plan_without_any_recovery_data_uses_load_only():
    plan = build_plan(as_of=AS_OF, activities=[], load_today=None, recovery=week_read([], [], AS_OF),
                      anchors=pace_anchors([], 14400), goal_seconds=14400, pr_comparison=None, mileage_miles=30)
    assert plan["targetMiles"] == 30 and plan["forcedNote"] is None


def test_recovery_view_has_no_recovery_score_and_reads_each_day():
    sleep, wellness = rows(["good", "low", "low", "good", "steady", "good", "good"])
    snapshot = Snapshot({"asOf": AS_OF.isoformat(), "athlete": {}, "activities": [], "sleep": sleep, "wellness": wellness}, sample=False)
    view = recovery_view(snapshot, days=7)
    assert "recoveryScore" not in view["baselines"] and all("recoveryScore" not in night for night in view["nights"])
    assert view["nights"][-1]["readiness"]["level"] == "good"
    assert view["nights"][-1]["bodyBatteryPeak"] == 85
    assert view["baselines"]["bodyBatteryPeak"] == 69.3
    assert "2 days read low on recovery" in view["story"]
    assert [flag["metric"] for flag in view["flags"]] == ["recovery_low"]


def test_low_recovery_flag_needs_two_low_days_within_a_week():
    sleep, wellness = rows(["low", "good", "good", "good", "good", "good", "good", "good", "good", "low"])
    assert not [flag for flag in detect_outliers([], wellness, sleep, [], []) if flag["metric"] == "recovery_low"]
    sleep, wellness = rows(["good", "good", "good", "good", "good", "low", "good", "low"])
    flags = [flag for flag in detect_outliers([], wellness, sleep, [], []) if flag["metric"] == "recovery_low"]
    assert len(flags) == 1 and flags[0]["date"] == AS_OF.isoformat()
    # A sleep feed with only a recovery score (which Garmin does not send here) raises nothing.
    assert not detect_outliers([], [], [{"date": AS_OF.isoformat(), "recoveryScore": 10}] * 6, [], [])
