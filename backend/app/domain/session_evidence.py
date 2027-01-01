"""Bounded actual-session evidence, shared by display, Coach and planning.

No planned workout, activity name, goal pace, or overall average proves effort.
Relative pace changes detect structure, not whether a prescribed workout was met.
"""
from __future__ import annotations
import math


def number(value):
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def segments(activity):
    rows = []
    # Use actual sample timing, not sample count (the stored trace is decimated).
    series = activity.get("series") or []
    for left, right in zip(series, series[1:]):
        if not isinstance(left, dict) or not isinstance(right, dict):
            continue
        t, end, pace = number(left.get("t")), number(right.get("t")), number(left.get("pace"))
        if t is None or end is None or pace is None:
            continue
        duration = (end - t) / 1000
        if 0 < duration <= 60 and 120 < pace < 900:
            rows.append({"seconds": duration, "pacePerKmSeconds": pace, "hr": number(left.get("hr"))})
    if rows:
        return rows, "samples"
    for split in (activity.get("splits") or [])[:100]:
        if not isinstance(split, dict):
            continue
        seconds, pace = number(split.get("durationSeconds")), number(split.get("pacePerKmSeconds"))
        if seconds and pace and 0 < seconds <= 3600 and 120 < pace < 900:
            rows.append({"seconds": seconds, "pacePerKmSeconds": pace, "hr": number(split.get("hr"))})
    return rows, "laps" if activity.get("splitsSource") == "laps" else "distance-splits"


def evidence(activity):
    rows, basis = segments(activity)
    duration = number(activity.get("durationSeconds")) or 0
    measured = sum(row["seconds"] for row in rows)
    coverage = min(1, measured / duration) if duration > 0 else 0
    result = {"basis": basis if rows else "summary-only", "coverage": round(coverage, 2),
              "structure": "unknown", "hard": None, "intervalCount": 0, "workMinutes": 0,
              "heartRateAvailable": any((row.get("hr") or 0) > 0 for row in rows),
              "zonesAvailable": False, "plannedSessionUsedAsProof": False}
    for key in ("trainingLoad", "aerobicTe", "anaerobicTe"):
        value = number(activity.get(key))
        if value is not None and value >= 0:
            result[key] = value
    # Fixed, explicit athlete corrections are authoritative; never send their free text.
    verdict = activity.get("verdict")
    verdict = verdict if isinstance(verdict, dict) else {}
    if verdict.get("source") == "you" and type(verdict.get("hard")) is bool:
        result.update(structure="user-reported-hard" if verdict["hard"] else "user-reported-easy", hard=verdict["hard"], basis="athlete")
        return result
    if rows and basis != "samples":
        result["recordedSplits"] = [{"minutes":round(r["seconds"]/60,1), "pacePerKmSeconds":round(r["pacePerKmSeconds"],1),
                                      **({"heartRate":round(r["hr"])} if r.get("hr") and 40 <= r["hr"] <= 230 else {})} for r in rows[:24]]
    if rows and coverage >= .7:
        ordered = sorted(rows, key=lambda row: row["pacePerKmSeconds"])
        def quantile(fraction):
            total = 0
            for row in ordered:
                total += row["seconds"]
                if total >= measured * fraction:
                    return row["pacePerKmSeconds"]
            return ordered[-1]["pacePerKmSeconds"]
        fast, slow = quantile(.2), quantile(.8)
        if slow >= fast * 1.18:
            cutoff = (fast + slow) / 2
            blocks = []
            for row in rows:
                work = row["pacePerKmSeconds"] < cutoff
                if not blocks or blocks[-1]["work"] != work:
                    blocks.append({"work": work, "seconds": 0, "paceSum": 0, "hrSum": 0, "hrSeconds": 0})
                block = blocks[-1]; seconds = row["seconds"]
                block["seconds"] += seconds; block["paceSum"] += row["pacePerKmSeconds"] * seconds
                if row.get("hr") and 40 <= row["hr"] <= 230:
                    block["hrSum"] += row["hr"] * seconds; block["hrSeconds"] += seconds
            work = [b for i,b in enumerate(blocks) if b["work"] and b["seconds"] >= 90 and (i == 0 or blocks[i-1]["seconds"] >= 45) and (i == len(blocks)-1 or blocks[i+1]["seconds"] >= 45)]
            # Three sustained repetitions, not strides or a single downhill/stop.
            if len(work) >= 3 and sum(b["seconds"] for b in work) >= 360:
                heart = [b["hrSum"]/b["hrSeconds"] for b in work if b["hrSeconds"]]
                rest = [b["hrSum"]/b["hrSeconds"] for b in blocks if not b["work"] and b["hrSeconds"]]
                confirmed = bool(heart and rest and sum(heart)/len(heart) >= sum(rest)/len(rest) + 3)
                result.update(structure="repeated-fast-segments", intervalCount=len(work), workMinutes=round(sum(b["seconds"] for b in work)/60,1),
                              heartRateCorroborates=confirmed, hard=True if confirmed else None,
                              workPacePerKmSeconds=round(sum(b["paceSum"] for b in work)/sum(b["seconds"] for b in work),1))
                # Bound the model context; the complete trace remains on the activity.
                result["segments"] = [{"role":"faster" if b["work"] else "slower", "minutes":round(b["seconds"]/60,1), "pacePerKmSeconds":round(b["paceSum"]/b["seconds"],1)} for b in blocks[:16]]
        elif slow <= fast * 1.08:
            result["structure"] = "steady"
    # Explicit measured reps can corroborate intervals without HR; never use plan reps.
    reps = [r for r in activity.get("reps") or [] if isinstance(r,dict) and r.get("kind") == "work"]
    sustained = []
    for rep in reps:
        seconds = number(rep.get("durationSeconds"))
        if seconds is None:
            distance, pace = number(rep.get("distanceMeters")), number(rep.get("pacePerKmSeconds"))
            seconds = distance * pace / 1000 if distance and pace else 0
        if seconds >= 90: sustained.append(seconds)
    if len(sustained) >= 2 and sum(sustained) >= 360:
        result.update(structure="recorded-reps", hard=True, intervalCount=len(sustained), workMinutes=round(sum(sustained)/60,1))
    # Garmin's effort scores measure physiological stress, including heat; pace
    # cannot negate them. Do not invent interval structure or an RPE/zone feed.
    if result["hard"] is None and ((number(activity.get("anaerobicTe")) or 0) >= 2.5 or (number(activity.get("aerobicTe")) or 0) >= 4):
        result.update(hard=True, structure=result["structure"] if result["intervalCount"] else "high-training-effect")
    result["needsEffortConfirmation"] = result["hard"] is None and (coverage < .7 or result["structure"] != "steady" or not result["heartRateAvailable"])
    return result
