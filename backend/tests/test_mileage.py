from app.services.mileage import running_mileage
from app.garmin.map import map_activity_summary


def run(id, date, meters=1609.344, **extra):
    return dict(id=id, date=date, sport="running", distanceMeters=meters, **extra)


def test_monday_year_boundary_dedup_and_non_running():
    a=run("1", "2026-12-31")
    rows=[a,a,run("2","2027-01-04",3218.688),run("3","2027-01-05"),dict(id="4",sport="cycling",date="2027-01-04",distanceMeters=99999)]
    result=running_mileage(rows,"2027-01-04","UTC")
    assert result["last7"]["miles"] == 3
    assert result["week"]["miles"] == 2
    assert result["week"]["start"] == "2027-01-04"


def test_timezone_midnight_dst_and_unknown_distance():
    rows=[run("1","2026-11-02",startedAtUtc="2026-11-02T01:30:00Z"),run("2","2026-11-02",None),run("3","2026-11-01",startedAtUtc="2026-11-01T06:30:00Z"),run("4","2026-11-01",startedAtUtc="2026-11-01T07:30:00Z")]
    result=running_mileage(rows,"2026-11-02","America/New_York")
    assert result["week"]["runs"] == 1
    assert result["week"]["missingDistance"] == 1
    assert result["last7"]["runs"] == 4
    assert result["last7"]["miles"] == 3


def test_all_sports_ingested_with_original_type_and_id():
    for sport in ["strength_training","yoga","rowing","walking","swimming"]:
        row=map_activity_summary({"activityId":99,"activityType":{"typeKey":sport},"startTimeLocal":"2026-11-08T12:00:00","duration":1800})
        assert row["id"] == "99"
        assert row["typeKey"] == sport
        assert row["sport"] != "running"
        assert row["durationSeconds"] == 1800
