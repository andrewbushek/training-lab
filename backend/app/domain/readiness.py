"""A daily recovery read built only from numbers Garmin actually sends.

Garmin's sleep feed on this connection has an overall sleep score but no
recovery score, so nothing in the app may depend on one. Instead each day is
read from three signals the connection does carry:

- Body Battery peak: the day's highest Body Battery (``bodyBatteryHigh``),
  which is how far the night recharged you. When the peak is missing the
  latest or end-of-day value stands in.
- Sleep score: Garmin's overall sleep score for the night.
- HRV against its own 7-day average: last night's HRV divided by the weekly
  average Garmin sends with it.

Thresholds, and why:

- Body Battery: Garmin's own bands are 76-100 high, 51-75 medium, 26-50 low
  and 0-25 very low. A peak of 76 or more is good; 50 or less is low.
- Sleep score: Garmin's bands are 90+ excellent, 80-89 good, 60-79 fair and
  under 60 poor. 80 or more is good; under 60 is low.
- HRV: night-to-night HRV normally wanders by a few percent. Within 3% of the
  7-day average (or above it) is good; more than 10% below it is low.

A day reads low only when at least two of the signals are low, so one noisy
number (a short night, one odd HRV reading) never marks a day on its own.
A day reads good when nothing is low and at least two signals are good (or the
only signal on file is good). Everything else reads steady.

The weekly plan eases off when at least 3 of the last 7 days read low and at
least 4 of those days have a read. One rough day is normal life; three in a
week is a pattern worth respecting. Days with no data never count as low.
These are training rules, not a medical assessment.
"""

from __future__ import annotations

from datetime import date, timedelta

BATTERY_GOOD, BATTERY_LOW = 76, 50
SLEEP_GOOD, SLEEP_LOW = 80, 60
HRV_GOOD_RATIO, HRV_LOW_RATIO = 0.97, 0.90
EASE_OFF_LOW_DAYS, EASE_OFF_MIN_DAYS = 3, 4

TITLES = {
    "good": "Recovered. Ready to train.",
    "steady": "Partly recovered. Go steady.",
    "low": "Low recovery. Take it easy.",
}
NOTES = {"good": "Ready", "steady": "Go steady", "low": "Take it easy"}


def _number(value) -> float | None:
    return float(value) if type(value) in (int, float) else None


def battery_peak(wellness: dict | None) -> int | None:
    """The day's Body Battery peak, falling back to the latest or end-of-day value."""
    row = wellness or {}
    for key in ("bodyBatteryHigh", "bodyBatteryLatest", "bodyBatteryEnd"):
        value = _number(row.get(key))
        if value is not None and 0 <= value <= 100:
            return int(round(value))
    return None


def _level(value: float, good: float, low: float, *, low_inclusive: bool) -> str:
    if value >= good:
        return "good"
    if value < low or (low_inclusive and value == low):
        return "low"
    return "steady"


def day_read(sleep: dict | None, wellness: dict | None) -> dict | None:
    """The recovery read for one day, or None when Garmin sent none of the three signals."""
    signals = []
    battery = battery_peak(wellness)
    if battery is not None:
        signals.append({"key": "bodyBattery", "value": battery,
                        "level": _level(battery, BATTERY_GOOD, BATTERY_LOW, low_inclusive=True)})
    score = _number((sleep or {}).get("overallScore"))
    if score is not None and 0 < score <= 100:
        signals.append({"key": "sleepScore", "value": int(round(score)),
                        "level": _level(score, SLEEP_GOOD, SLEEP_LOW, low_inclusive=False)})
    hrv = _number((wellness or {}).get("hrv"))
    weekly = _number((wellness or {}).get("hrvWeeklyAvg"))
    if hrv and weekly and hrv > 0 and weekly > 0:
        ratio = hrv / weekly
        signals.append({"key": "hrv", "value": round(hrv), "weeklyAvg": round(weekly), "ratio": round(ratio, 3),
                        "level": _level(ratio, HRV_GOOD_RATIO, HRV_LOW_RATIO, low_inclusive=False)})
    if not signals:
        return None
    lows = sum(signal["level"] == "low" for signal in signals)
    goods = sum(signal["level"] == "good" for signal in signals)
    if lows >= 2:
        level = "low"
    elif lows == 0 and (goods >= 2 or (len(signals) == 1 and goods == 1)):
        level = "good"
    else:
        level = "steady"
    return {"level": level, "title": TITLES[level], "note": NOTES[level], "signals": signals, "lowSignals": lows}


def describe(read: dict | None) -> str:
    """One plain sentence naming the numbers behind a day's read."""
    if not read:
        return ""
    parts = []
    for signal in read["signals"]:
        if signal["key"] == "bodyBattery":
            parts.append(f"Body Battery peaked at {signal['value']}")
        elif signal["key"] == "sleepScore":
            parts.append(f"sleep score {signal['value']}")
        else:
            parts.append(f"HRV {signal['value']} ms against a 7-day average of {signal['weeklyAvg']}")
    text = ", ".join(parts)
    return text[0].upper() + text[1:] + "."


def _by_date(rows: list[dict]) -> dict[str, dict]:
    return {str(row["date"])[:10]: row for row in rows if row.get("date")}


def week_read(sleep: list[dict], wellness: list[dict], as_of: date, days: int = 7) -> dict:
    """How the last seven days read, and whether the plan should ease off."""
    sleep_by, wellness_by = _by_date(sleep), _by_date(wellness)
    reads = []
    for offset in range(days - 1, -1, -1):
        key = (as_of - timedelta(days=offset)).isoformat()
        read = day_read(sleep_by.get(key), wellness_by.get(key))
        if read:
            reads.append({"date": key, **read})
    low = [row["date"] for row in reads if row["level"] == "low"]
    peaks = [signal["value"] for row in reads for signal in row["signals"] if signal["key"] == "bodyBattery"]
    return {
        "daysRead": len(reads),
        "lowDays": len(low),
        "lowDates": low,
        "batteryPeakAverage": round(sum(peaks) / len(peaks), 1) if peaks else None,
        "easeOff": len(low) >= EASE_OFF_LOW_DAYS and len(reads) >= EASE_OFF_MIN_DAYS,
    }
