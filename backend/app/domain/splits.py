"""Per-kilometre splits worked out from a run's recorded samples.

Garmin's split and lap endpoints are not available on this connection, but the
activity detail samples are. Two ways in, both producing the same row shape as
Garmin's own splits (``km``, ``distanceMeters``, ``durationSeconds``,
``pacePerKmSeconds``, ``hr``, ``elevationGain``):

- ``splits_from_points``: full-resolution samples read at sync time. Each
  sample carries Garmin's running distance and moving time, so the time at
  every kilometre mark is interpolated directly. This is close to what the
  watch shows.
- ``splits_from_series``: the stored, thinned-out ``{t, hr, pace}`` series of
  runs synced before splits were derived. Distance is rebuilt by adding up
  time divided by pace between samples, then scaled so it ends at the run's
  recorded distance. Long gaps between samples (auto-pause) count as one
  ordinary sample gap. This is an estimate: a single kilometre can be off by a
  few seconds, more on runs with many stops.

A final partial kilometre is kept when it is at least 100 m long. Its pace is
still per kilometre; its ``distanceMeters`` says how long it was.
"""

from __future__ import annotations

import math
from bisect import bisect_left

MIN_FINAL_METERS = 100
STOPPED_PACE = 1200  # slower than 20 min/km is standing still, not running


def _finite(value) -> float | None:
    if type(value) not in (int, float) or isinstance(value, bool):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def splits_from_points(points: list[tuple]) -> list[dict]:
    """Points are (distance m, moving time s, heart rate, elevation m), cumulative and in order."""
    clean: list[tuple[float, float, float | None, float | None]] = []
    for point in points:
        distance, seconds = _finite(point[0]), _finite(point[1])
        if distance is None or seconds is None or distance < 0 or seconds < 0:
            continue
        if clean and (distance < clean[-1][0] or seconds < clean[-1][1]):
            continue  # a sample that runs backwards is a glitch
        hr = _finite(point[2]) if len(point) > 2 else None
        elevation = _finite(point[3]) if len(point) > 3 else None
        clean.append((distance, seconds, hr if hr and 25 <= hr <= 250 else None, elevation))
    if len(clean) < 2:
        return []
    if clean[0][0] > 0:
        clean.insert(0, (0.0, 0.0, None, clean[0][3]))  # the run starts at zero, even if the first sample comes later
    total = clean[-1][0]
    full = int(total // 1000)
    marks = [k * 1000.0 for k in range(full + 1)]
    if total - full * 1000 >= MIN_FINAL_METERS:
        marks.append(total)
    if len(marks) < 2:
        return []
    distances = [row[0] for row in clean]

    def time_at(meters: float) -> float:
        index = bisect_left(distances, meters)
        if index <= 0:
            return clean[0][1]
        if index >= len(clean):
            return clean[-1][1]
        (d0, t0, *_), (d1, t1, *_) = clean[index - 1], clean[index]
        if d1 == d0:
            return t1
        return t0 + (t1 - t0) * (meters - d0) / (d1 - d0)

    buckets = [{"hrTime": 0.0, "hrSum": 0.0, "gain": 0.0, "hasElevation": False} for _ in marks[1:]]
    for (d0, t0, _, e0), (d1, t1, hr, e1) in zip(clean, clean[1:]):
        middle = (d0 + d1) / 2
        slot = min(len(buckets) - 1, int(middle // 1000))
        bucket = buckets[slot]
        if hr is not None and t1 > t0:
            bucket["hrTime"] += t1 - t0
            bucket["hrSum"] += hr * (t1 - t0)
        if e0 is not None and e1 is not None:
            bucket["hasElevation"] = True
            if e1 > e0:
                bucket["gain"] += e1 - e0

    rows = []
    for index, (start, end) in enumerate(zip(marks, marks[1:])):
        meters = end - start
        seconds = time_at(end) - time_at(start)
        bucket = buckets[index]
        rows.append({
            "km": index + 1,
            "distanceMeters": round(meters, 1),
            "durationSeconds": round(seconds, 1),
            "pacePerKmSeconds": round(seconds / (meters / 1000), 1) if seconds > 0 and meters > 0 else None,
            "hr": int(round(bucket["hrSum"] / bucket["hrTime"])) if bucket["hrTime"] else None,
            "elevationGain": round(bucket["gain"], 1) if bucket["hasElevation"] else None,
        })
    return rows


def splits_from_series(series: list[dict], distance_meters) -> list[dict]:
    """Estimate splits from a thinned {t, hr, pace} series, scaled to the run's recorded distance."""
    rows = []
    for row in series or []:
        if not isinstance(row, dict):
            continue
        t = _finite(row.get("t"))
        if t is None:
            continue
        rows.append((t / 1000 if t > 1e11 else t, _finite(row.get("pace")), _finite(row.get("hr"))))
    rows.sort(key=lambda row: row[0])
    if len(rows) < 8:
        return []
    gaps = sorted(b[0] - a[0] for a, b in zip(rows, rows[1:]) if b[0] > a[0])
    if not gaps:
        return []
    typical = gaps[len(gaps) // 2]
    distance = moving = 0.0
    points = [(0.0, 0.0, rows[0][2], None)]
    for (t0, _, _), (t1, pace, hr) in zip(rows, rows[1:]):
        gap = t1 - t0
        if gap <= 0:
            continue
        if gap > 3 * typical:
            gap = typical  # the watch was paused; only one ordinary gap was running
        if pace is None or pace <= 0 or pace > STOPPED_PACE:
            continue  # standing still: no distance, and not moving time
        distance += gap / pace * 1000
        moving += gap
        points.append((distance, moving, hr, None))
    recorded = _finite(distance_meters)
    if distance < 1000 or not recorded or recorded < 1000:
        return []
    scale = recorded / distance
    return splits_from_points([(d * scale, t, hr, e) for d, t, hr, e in points])
