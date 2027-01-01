"""Fields Garmin never sends on this connection must not reach the screens or Coach as placeholders."""

from datetime import date, timedelta

from app.services.coach import build_context
from app.services.views import activity_view, fitness_view, load_view, today_view
from app.store.memory import Snapshot

AS_OF = date(2026, 11, 6)


def live_like_snapshot() -> Snapshot:
    """Shaped like the live store: no recovery/quality scores, no Garmin load, splits or predictions."""
    activities, sleep, wellness = [], [], []
    for offset in range(40):
        day = (AS_OF - timedelta(days=offset)).isoformat()
        sleep.append({"date": day, "overallScore": 75, "totalSleepSeconds": 26000})
        wellness.append({"date": day, "hrv": 60, "hrvWeeklyAvg": 62, "bodyBatteryHigh": 80, "bodyBatteryLatest": 55})
        if offset % 2 == 0:
            activities.append({"id": f"r{offset}", "sport": "running", "date": day, "name": "Run", "distanceMeters": 10000,
                               "durationSeconds": 3000, "pacePerKmSeconds": 300, "trainingLoad": 120, "splits": [], "reps": []})
    return Snapshot({"asOf": AS_OF.isoformat(), "athlete": {"prBuildStart": (AS_OF - timedelta(days=35)).isoformat(),
                                                            "prBuildEnd": (AS_OF - timedelta(days=7)).isoformat()},
                     "activities": activities, "sleep": sleep, "wellness": wellness}, sample=False)


def test_sleep_card_and_activity_context_carry_no_recovery_score():
    snapshot = live_like_snapshot()
    today = today_view(snapshot)
    assert "recoveryScore" not in today["sleep"] and "qualityScore" not in today["sleep"]
    context = activity_view(snapshot, "r0")["activity"]["context"]
    assert "recoveryScore" not in context and context["bodyBattery"] == 80


def test_load_is_always_the_app_estimate():
    current = load_view(snapshot := live_like_snapshot())["current"]
    assert current["source"] == "modeled"
    snapshot.garmin_load = [{"date": AS_OF.isoformat(), "ctl": 1, "atl": 99}]
    assert load_view(snapshot)["current"]["ctl"] != 1


def test_pr_build_peak_fitness_comes_from_the_apps_own_load_history():
    comparison = fitness_view(live_like_snapshot())["prComparison"]
    assert comparison["reconstructed"] is False and comparison["avgWeeklyMiles"]
    assert comparison["peakCtl"] is not None and all(row["ctl"] is not None for row in comparison["weeks"])


def test_coach_context_has_no_never_sent_fields():
    context = build_context(live_like_snapshot())
    assert "garminLoad" not in context
    assert all("recoveryScore" not in row for row in context["sleep"])
    assert context["wellness"][-1]["bodyBatteryHigh"] == 80
