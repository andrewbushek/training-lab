"""The app's own VO2 max estimate, for when Garmin does not share its number.

Method, in plain words: on a steady run your heart rate tells how hard you are
working as a fraction of your maximum, and your pace tells how much oxygen
that work costs. Divide one by the other and you get the oxygen you could use
at 100%: VO2 max. This is the same idea a watch uses (the heart-rate to speed
relationship), with simpler inputs.

  1. Oxygen cost of the pace: Daniels and Gilbert's running-economy curve,
     VO2 = -4.60 + 0.182258*v + 0.000104*v^2, with v in metres per minute.
     Pace is first corrected for heat when the run has matched weather, so a
     hot day does not read as lost fitness.
  2. Effort as a fraction of maximum: heart-rate reserve,
     (average HR - resting HR) / (max HR - resting HR). Heart-rate reserve
     tracks oxygen-uptake reserve closely (Swain and Leutholtz).
  3. VO2 max = 3.5 + (cost - 3.5) / fraction.

Each run gives one noisy reading (drift, hills, stops, a strap that slipped),
so the reported value is the median of the last four weeks of runs. It needs
at least three usable runs. Nothing is reported from fewer.

It is an estimate, and it leans low: Garmin's resting heart rate is the
overnight low, which is below the heart rate the body idles at when upright,
and warm-weather easy runs raise heart rate for the same pace. Expect it to
read a few points under a watch and to move more slowly. The trend matters
more than the level. It is shown as the app's estimate everywhere, never as
Garmin's.

A per-athlete fit of heart rate against pace (closer to what a watch does) was
tried on real data and rejected: with nearly all runs at one pace there is no
spread to fit, and the result was meaningless.

Race times from it use the same Daniels and Gilbert model (the fraction of
VO2 max a runner can hold falls with race duration). They assume the training
to go the distance, so treat them as what current fitness could support.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import median

WINDOW_DAYS = 28
MIN_RUNS = 3
MIN_SECONDS = 20 * 60
MIN_METERS = 3000
RACES = {"fiveK": 5000.0, "tenK": 10000.0, "half": 21097.5, "marathon": 42195.0}


def oxygen_cost(meters_per_minute: float) -> float:
    return -4.60 + 0.182258 * meters_per_minute + 0.000104 * meters_per_minute ** 2


def sustainable_fraction(minutes: float) -> float:
    """Share of VO2 max that can be held for a race of this many minutes."""
    return 0.8 + 0.1894393 * math.exp(-0.012778 * minutes) + 0.2989558 * math.exp(-0.1932605 * minutes)


def race_seconds(vo2max: float, meters: float) -> int | None:
    """Time for a distance at this VO2 max, by bisection on the Daniels-Gilbert model."""
    if not 20 <= vo2max <= 95:
        return None

    def needed(minutes: float) -> float:
        return oxygen_cost(meters / minutes) / sustainable_fraction(minutes)

    low, high = meters / 500.0, meters / 50.0  # between 500 and 50 metres per minute
    if needed(low) < vo2max or needed(high) > vo2max:
        return None
    for _ in range(60):
        mid = (low + high) / 2
        if needed(mid) > vo2max:
            low = mid
        else:
            high = mid
    return round(high * 60)


def predictions(vo2max: float, day: str) -> dict | None:
    times = {name: race_seconds(vo2max, meters) for name, meters in RACES.items()}
    return {"date": day, **times} if all(times.values()) else None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _number(value) -> float | None:
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def max_heart_rate(activities: list[dict], age: int | None, as_of: date) -> tuple[float | None, str]:
    """The highest heart rate actually seen on a run in the last year, guarding against one-off spikes."""
    peaks = sorted((hr for activity in activities
                    if activity.get("sport") == "running" and (day := _day(activity.get("date"))) and 0 <= (as_of - day).days <= 365
                    and (hr := _number(activity.get("maxHr"))) and 150 <= hr <= 215), reverse=True)
    if len(peaks) >= 5:
        # Second-highest of the year: a single glitchy spike cannot set the ceiling.
        return peaks[1], "the highest heart rate on your runs in the last year"
    if peaks:
        return peaks[0], "the highest heart rate on your runs so far"
    if age:
        return round(208 - 0.7 * age), "an age-based estimate, since no run has a peak heart rate yet"
    return None, ""


def resting_heart_rate(wellness: list[dict], as_of: date) -> tuple[float | None, str]:
    recent = [hr for row in wellness if (day := _day(row.get("date"))) and 0 <= (as_of - day).days <= 28
              and (hr := _number(row.get("restingHeartRate"))) and 30 <= hr <= 100]
    if recent:
        return median(recent), "your resting heart rate over the last four weeks"
    return None, ""


def run_reading(activity: dict, hr_max: float, hr_rest: float) -> float | None:
    """One run's VO2 max reading, or None when the run cannot give a fair one."""
    if activity.get("sport") != "running":
        return None
    seconds, meters, hr = _number(activity.get("durationSeconds")), _number(activity.get("distanceMeters")), _number(activity.get("avgHr"))
    pace = _number(activity.get("adjPacePerKmSeconds")) or _number(activity.get("pacePerKmSeconds"))
    if not seconds or not meters or not hr or not pace or seconds < MIN_SECONDS or meters < MIN_METERS or not 150 <= pace <= 540:
        return None
    fraction = (hr - hr_rest) / (hr_max - hr_rest)
    # Below about 55% the relationship is unreliable (walk breaks, warm-ups);
    # above 97% the average is at the ceiling and the maths blows up.
    if not 0.55 <= fraction <= 0.97:
        return None
    value = 3.5 + (oxygen_cost(60000.0 / pace) - 3.5) / fraction
    return value if 25 <= value <= 90 else None


def estimate(activities: list[dict], wellness: list[dict], age: int | None, as_of: date) -> dict:
    """Daily series plus the inputs it rests on. An empty series means not enough to go on."""
    hr_max, max_source = max_heart_rate(activities, age, as_of)
    hr_rest, rest_source = resting_heart_rate(wellness, as_of)
    basis = {"maxHeartRate": hr_max, "maxHeartRateSource": max_source, "restingHeartRate": hr_rest,
             "restingHeartRateSource": rest_source, "windowDays": WINDOW_DAYS, "runsUsed": 0, "missing": None}
    if hr_max is None or hr_rest is None or hr_max - hr_rest < 60:
        basis["missing"] = ("resting heart rate" if hr_rest is None else "a peak heart rate from a run")
        return {"series": [], "basis": basis}
    readings = sorted(((day, value) for activity in activities
                       if (day := _day(activity.get("date"))) and day <= as_of and (value := run_reading(activity, hr_max, hr_rest))),
                      key=lambda item: item[0])
    series = []
    for day in sorted({day for day, _ in readings}):
        window = [value for when, value in readings if 0 <= (day - when).days < WINDOW_DAYS]
        if len(window) >= MIN_RUNS:
            series.append({"date": day.isoformat(), "value": round(median(window), 1), "runs": len(window)})
    if series:
        basis["runsUsed"] = series[-1]["runs"]
    else:
        basis["missing"] = f"at least {MIN_RUNS} steady runs of 20 minutes or more with heart rate in four weeks"
    return {"series": series, "basis": basis}
