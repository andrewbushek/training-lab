"""Official Personal API units and narrowly scoped old-cache compatibility."""

from datetime import date

import pytest

from app.garmin.map import ACTIVITY_MAPPING_VERSION, activity_patch, map_activity_summary, map_splits, normalize_cached_activity
from app.store.memory import file_live_store
from app.garmin.sync import empty_pull


def raw(**overrides):
    return {"activityId": 1, "startTimeLocal": "2026-11-06", "activityTypeKey": "running", "distance": 42000, "duration": 12000, "averageSpeed": 3.5, **overrides}


def test_stride_cm_is_independent_of_distance_and_contact_oscillation_units_stay_correct():
    mapped = map_activity_summary(raw(avgStrideLength=123.456789, avgGroundContactTime=250, avgVerticalOscillation=8.4))
    assert mapped["strideLengthM"] == pytest.approx(1.23456789)
    assert mapped["strideLengthUnit"] == "m"
    assert mapped["groundContactMs"] == 250
    assert mapped["verticalOscCm"] == 8.4
    assert mapped["mappingVersion"] == ACTIVITY_MAPPING_VERSION


def test_official_long_activity_does_not_trigger_legacy_distance_speed_elevation_or_time_heuristics():
    mapped = map_activity_summary(raw(activityTypeKey="cycling", distance=150000, duration=18000, averageSpeed=8.5, elevationGain=1200, avgStrideLength=110))
    assert mapped["distanceMeters"] == 150000
    assert mapped["durationSeconds"] == 18000
    assert mapped["pacePerKmSeconds"] == pytest.approx(round(1000 / 8.5, 1))
    assert mapped["elevationGain"] == 1200
    assert mapped["strideLengthM"] == 1.1


def test_official_long_split_duration_is_seconds():
    split = map_splits([{"distance": 40000, "duration": 12000}])[0]
    assert split["durationSeconds"] == 12000
    assert split["pacePerKmSeconds"] == 300


@pytest.mark.parametrize("stride", [1.14, 10, None])
def test_legacy_already_converted_stride_is_preserved(stride):
    row = {"source": "garmin-personal-api", "strideLengthM": stride}
    assert normalize_cached_activity(row) == row


def test_legacy_stride_repair_is_source_version_gated_and_idempotent_without_touching_other_units():
    old = {"source": "garmin-personal-api", "strideLengthM": 114, "durationSeconds": 12, "distanceMeters": 1500}
    fixed = normalize_cached_activity(old)
    assert fixed["strideLengthM"] == pytest.approx(1.14)
    assert fixed["strideLengthUnit"] == "m"
    assert normalize_cached_activity(fixed) == fixed
    assert old["strideLengthM"] == 114
    assert fixed["durationSeconds"] == 12 and fixed["distanceMeters"] == 1500
    for row in ({**old, "source": "sample"}, {**old, "mappingVersion": 2}, {**old, "strideLengthUnit": "m"}):
        assert normalize_cached_activity(row) == row
    # Marker prevents repeated division even for an extreme old value that
    # remains over the compatibility threshold after its single conversion.
    extreme = normalize_cached_activity({**old, "strideLengthM": 2000})
    assert normalize_cached_activity(extreme) == extreme


def test_snapshot_repairs_legacy_stride_on_read_without_persisting_a_migration(tmp_path):
    store = file_live_store(tmp_path / "live.json")
    pulled = empty_pull(date(2026, 11, 6), date(2026, 11, 6))
    pulled["activities"] = [{"id": "1", "date": "2026-11-06", "source": "garmin-personal-api", "strideLengthM": 114}]
    store.merge_pull(pulled, {})
    original = store.path.read_bytes()
    assert store.snapshot().activities[0]["strideLengthM"] == 1.14
    assert store.path.read_bytes() == original


def test_version_two_unknown_unit_fields_replace_ambiguous_old_values_without_erasing_enrichment(tmp_path):
    store = file_live_store(tmp_path / "live.json")
    pulled = empty_pull(date(2026, 11, 6), date(2026, 11, 6))
    pulled["activities"] = [{"id": "1", "date": "2026-11-06", "source": "garmin-personal-api", "strideLengthM": 114, "splits": [{"km": 1}], "tempC": 22}]
    store.merge_pull(pulled, {})
    corrected = map_activity_summary(raw())
    assert corrected["strideLengthM"] is None
    assert "strideLengthM" in activity_patch(corrected)
    pulled["activities"] = [corrected]
    store.merge_pull(pulled, {})
    cached = store.snapshot().activities[0]
    assert cached["mappingVersion"] == 2 and cached["strideLengthM"] is None
    assert cached["splits"] == [{"km": 1}] and cached["tempC"] == 22
