"""Race board from the private profile and available predictions."""

from __future__ import annotations

from app.domain.athlete import bq_age_group, bq_cutoff_seconds, bq_target_seconds
from app.domain.format import fmt_clock, fmt_pace_km, fmt_pace_mi


def latest_prediction(predictions: list[dict]) -> dict | None:
    rows = [row for row in predictions if row.get("marathon")]
    if not rows:
        return None
    return sorted(rows, key=lambda row: row["date"])[-1]


def goal_board(athlete: dict, predictions: list[dict]) -> dict:
    predicted = latest_prediction(predictions)
    predicted_s = int(predicted["marathon"]) if predicted else None
    goal_s = int(athlete["goalMarathonSeconds"]) if athlete.get("goalMarathonSeconds") else None
    pr_s = int(athlete["prMarathonSeconds"]) if athlete.get("prMarathonSeconds") else None
    bq_s = bq_target_seconds(athlete)
    cutoff_s = bq_cutoff_seconds(athlete)
    group = bq_age_group(athlete)
    markers = [
        {"key": "goal", "label": "Marathon goal", "seconds": goal_s},
        {"key": "cutoff", "label": "Cutoff target", "seconds": cutoff_s},
        {"key": "bq", "label": f"BQ {group}", "seconds": bq_s},
    ]
    if pr_s:
        markers.append({"key": "pr", "label": "Marathon PR", "seconds": pr_s})
    if predicted_s:
        markers.append({"key": "predicted", "label": "Predicted", "seconds": predicted_s})
    markers = [item for item in markers if item["seconds"] is not None]
    markers.sort(key=lambda item: item["seconds"])
    goal_pace = goal_s / 42.195 if goal_s else None
    return {
        "goalSeconds": goal_s,
        "goalLabel": fmt_clock(goal_s),
        "goalPaceMi": fmt_pace_mi(goal_pace),
        "goalPaceKm": fmt_pace_km(goal_pace),
        "prSeconds": pr_s,
        "prLabel": fmt_clock(pr_s) if pr_s else None,
        "prRaceName": athlete.get("prRaceName") or "",
        "prDate": athlete.get("prDate") or "",
        "prBuildStart": athlete.get("prBuildStart"),
        "prBuildEnd": athlete.get("prBuildEnd"),
        "bqSeconds": bq_s,
        "bqLabel": fmt_clock(bq_s),
        "bqAgeGroup": group,
        "bq35Label": fmt_clock((athlete.get("bqTargets") or {}).get("35-39")),
        "cutoffSeconds": cutoff_s,
        "cutoffLabel": fmt_clock(cutoff_s),
        "cutoffBufferMin": int(athlete["bqCutoffBufferSeconds"]) // 60 if athlete.get("bqCutoffBufferSeconds") is not None else None,
        "triathlonGoal": athlete.get("triathlonGoal") or "",
        "predictedSeconds": predicted_s,
        "predictedLabel": fmt_clock(predicted_s) if predicted_s else None,
        "predictedAsOf": predicted["date"] if predicted else None,
        "halfLabel": fmt_clock(predicted.get("half")) if predicted and predicted.get("half") else None,
        "tenKLabel": fmt_clock(predicted.get("tenK")) if predicted and predicted.get("tenK") else None,
        "fiveKLabel": fmt_clock(predicted.get("fiveK")) if predicted and predicted.get("fiveK") else None,
        "gapToGoalSeconds": (predicted_s - goal_s) if predicted_s and goal_s else None,
        "gapToCutoffSeconds": (predicted_s - cutoff_s) if predicted_s and cutoff_s else None,
        "gapToBqSeconds": (predicted_s - bq_s) if predicted_s and bq_s else None,
        "gapToPrSeconds": (predicted_s - pr_s) if predicted_s and pr_s else None,
        "markers": markers,
        "age": athlete.get("currentAge"),
    }
