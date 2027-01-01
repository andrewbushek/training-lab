"""JSON-backed snapshots for demo mode and for local live sync."""

from __future__ import annotations

import json
import os
import threading
import tempfile
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

from app.domain.athlete import default_athlete, merge_athlete
from app.garmin.map import activity_patch, normalize_cached_activity

def _v2_root() -> Path:
    override = os.getenv("LAB_ROOT")
    if override:
        return Path(override)
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "fixtures" / "sample.json").exists():
            return parent
    return here.parents[3]


V2_ROOT = _v2_root()
SAMPLE_PATH = V2_ROOT / "fixtures" / "sample.json"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Snapshot:
    def __init__(self, payload: dict, sample: bool):
        self.sample = sample
        self.as_of = payload.get("asOf") or datetime.now(timezone.utc).date().isoformat()
        self.athlete = merge_athlete(payload.get("athlete"))
        self.activities = [normalize_cached_activity(row) for row in payload.get("activities") or []]
        self.sleep = list(payload.get("sleep") or [])
        self.wellness = list(payload.get("wellness") or [])
        self.vo2 = list(payload.get("vo2") or [])
        self.predictions = list(payload.get("predictions") or [])
        self.prior_loads = list(payload.get("priorLoads") or [])
        self.pr_build_weeks = list(payload.get("prBuildWeeks") or [])
        self.notes = list(payload.get("notes") or [])
        self.sync = dict(payload.get("sync") or {})
        self.garmin_load = list(payload.get("garminLoad") or [])
        self.plan_preferences = dict(payload.get("planPreferences") or {})
        # The saved road to race day (app/domain/season.py), or None.
        self.season = dict(payload["season"]) if isinstance(payload.get("season"), dict) and payload["season"] else None

    def to_dict(self) -> dict:
        return {
            "asOf": self.as_of,
            "athlete": self.athlete,
            "activities": self.activities,
            "sleep": self.sleep,
            "wellness": self.wellness,
            "vo2": self.vo2,
            "predictions": self.predictions,
            "priorLoads": self.prior_loads,
            "prBuildWeeks": self.pr_build_weeks,
            "notes": self.notes,
            "sync": self.sync,
            "garminLoad": self.garmin_load,
            "planPreferences": self.plan_preferences,
            "season": self.season,
        }


class JsonStore:
    sample = False

    def __init__(self, path: Path, sample: bool, base_payload: dict | None = None):
        self.path = path
        self.sample = sample
        self._lock = threading.Lock()
        self._base = base_payload or {}
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def snapshot(self) -> Snapshot:
        with self._lock:
            payload = deepcopy(self._base)
            if self.path.exists():
                extra = json.loads(self.path.read_text(encoding="utf-8"))
                payload = _merge_overlay(payload, extra, replace_lists=not self.sample)
            if self.sample:
                payload["athlete"] = merge_athlete(payload.get("athlete"))
            return Snapshot(payload, sample=self.sample)

    def update_athlete(self, patch: dict) -> dict:
        with self._lock:
            current = self._read()
            merged = merge_athlete({**current.get("athlete", {}), **patch})
            current["athlete"] = merged
            self._write(current)
            return merged

    def create_note_once(self, note: dict) -> dict:
        with self._lock:
            current = self._read()
            notes = list(current.get("notes") or self._base.get("notes") or [])
            existing = next((n for n in notes if n.get("id") == note["id"]), None)
            if existing is not None:
                return existing
            notes.insert(0, note)
            current["notes"] = notes
            self._write(current)
            return note

    def add_note(self, note: dict) -> dict:
        with self._lock:
            current = self._read()
            notes = list(current.get("notes") or self._base.get("notes") or [])
            notes.insert(0, note)
            current["notes"] = notes
            self._write(current)
            return note

    def update_plan_preferences(self, preferences: dict) -> dict:
        with self._lock:
            current = self._read()
            current["planPreferences"] = deepcopy(preferences)
            self._write(current)
            return deepcopy(preferences)

    def update_activity(self, activity_id: str, patch: dict) -> bool:
        """Merge fields into one stored activity. A sync never touches these fields."""
        with self._lock:
            known = {str(row.get("id")) for row in self._base.get("activities") or []}
            current = self._read()
            rows = current.get("activities") or []
            row = next((item for item in rows if str(item.get("id")) == str(activity_id)), None)
            if row is not None:
                row.update(deepcopy(patch))
            elif str(activity_id) in known:
                # Sample activities live in the read-only base; keep the change beside them.
                patches = current.setdefault("activityPatches", {})
                patches[str(activity_id)] = {**patches.get(str(activity_id), {}), **deepcopy(patch)}
            else:
                return False
            self._write(current)
            return True

    def update_season(self, season: dict) -> dict:
        with self._lock:
            current = self._read()
            current["season"] = deepcopy(season)
            self._write(current)
            return deepcopy(season)

    # Small standalone records (morning brief, weekly review, owner pointer,
    # push subscriptions). Kept beside the training data, never inside it.
    def read_extra(self, key: str) -> dict | None:
        with self._lock:
            value = (self._read().get("extras") or {}).get(key)
            return deepcopy(value) if isinstance(value, dict) else None

    def write_extra(self, key: str, record: dict) -> dict:
        with self._lock:
            current = self._read()
            current["extras"] = {**(current.get("extras") or {}), key: deepcopy(record)}
            self._write(current)
            return deepcopy(record)

    def update_note(self, note_id: str, patch: dict) -> dict | None:
        with self._lock:
            current = self._read()
            notes = list(current.get("notes") or self._base.get("notes") or [])
            updated = None
            for note in notes:
                if note.get("id") == note_id:
                    if "starred" in patch:
                        note["starred"] = bool(patch["starred"])
                    if "deleted" in patch:
                        note["deleted"] = bool(patch["deleted"])
                    if "body" in patch and patch["body"] is not None:
                        note["body"] = str(patch["body"])
                    updated = note
                    break
            if updated is None:
                return None
            current["notes"] = notes
            self._write(current)
            return updated

    def merge_pull(self, pulled: dict, summary: dict) -> None:
        if self.sample:
            raise RuntimeError("Demo mode does not store Garmin pulls.")
        with self._lock:
            current = self._read()
            current["activities"] = _merge_by_id(current.get("activities") or [], pulled.get("activities") or [])
            current["sleep"] = _merge_by_date(current.get("sleep") or [], pulled.get("sleep") or [])
            current["wellness"] = _merge_by_date(current.get("wellness") or [], pulled.get("wellness") or [])
            current["vo2"] = _merge_by_date(current.get("vo2") or [], pulled.get("vo2") or [])
            current["predictions"] = _merge_by_date(current.get("predictions") or [], pulled.get("predictions") or [])
            if pulled.get("garminLoad"):
                current["garminLoad"] = _merge_by_date(current.get("garminLoad") or [], pulled["garminLoad"])
            current["asOf"] = pulled.get("end") or current.get("asOf")
            current["sync"] = summary
            self._write(current)

    def save_token(self, access_token: str, expires_at: float, fingerprint: str) -> None:
        path = self.path.parent / "token.json"
        payload = {"accessToken": access_token, "expiresAt": expires_at, "fingerprint": fingerprint}
        _write_private_json(path, payload)

    def read_token(self) -> dict | None:
        path = self.path.parent / "token.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _read(self) -> dict:
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        if self.sample:
            return {}
        return {
            "asOf": datetime.now(timezone.utc).date().isoformat(),
            "athlete": default_athlete(),
            "activities": [],
            "sleep": [],
            "wellness": [],
            "vo2": [],
            "predictions": [],
            "priorLoads": [],
            "prBuildWeeks": [],
            "notes": [],
            "sync": {},
        }

    def _write(self, payload: dict) -> None:
        _write_private_json(self.path, payload)


def _write_private_json(path: Path, payload: dict) -> None:
    # mkstemp creates the file as mode 0600 before writing any credentials or
    # health data on POSIX. Windows also relies on the user's directory ACLs.
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".private-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _merge_overlay(base: dict, extra: dict, replace_lists: bool) -> dict:
    merged = deepcopy(base)
    if extra.get("athlete"):
        merged["athlete"] = {**(merged.get("athlete") or {}), **extra["athlete"]}
    if "notes" in extra:
        merged["notes"] = extra["notes"]
    if "planPreferences" in extra:
        merged["planPreferences"] = extra["planPreferences"]
    if "season" in extra:
        merged["season"] = extra["season"]
    for activity in merged.get("activities") or []:
        change = (extra.get("activityPatches") or {}).get(str(activity.get("id")))
        if change:
            activity.update(change)
    if extra.get("sync"):
        merged["sync"] = extra["sync"]
    if replace_lists:
        for key in ("activities", "sleep", "wellness", "vo2", "predictions", "priorLoads", "prBuildWeeks", "garminLoad"):
            if key in extra:
                merged[key] = extra[key]
        if extra.get("asOf"):
            merged["asOf"] = extra["asOf"]
    return merged


def _merge_by_id(existing: list[dict], incoming: list[dict]) -> list[dict]:
    by_id = {item["id"]: item for item in existing}
    for item in incoming:
        by_id[item["id"]] = {**by_id.get(item["id"], {}), **activity_patch(item)}
    return sorted(by_id.values(), key=lambda item: (item.get("date") or "", item.get("id") or ""))


def _merge_by_date(existing: list[dict], incoming: list[dict]) -> list[dict]:
    by_date = {item["date"]: item for item in existing}
    for item in incoming:
        by_date[item["date"]] = {**by_date.get(item["date"], {}), **{key: value for key, value in item.items() if value not in (None, "", [])}}
    return [by_date[key] for key in sorted(by_date)]


def load_sample() -> dict:
    if not SAMPLE_PATH.exists():
        raise FileNotFoundError(f"Missing sample fixture at {SAMPLE_PATH}. Run fixtures/generate_sample.py.")
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def ending_on(sample: dict, day: date) -> dict:
    """The same invented training, moved in time so that its last session is on this day."""
    later = day - date.fromisoformat(max(row["date"] for row in sample["activities"]))
    moved = lambda text: (date.fromisoformat(text[:10]) + later).isoformat() + text[10:]
    dated = ("activities", "sleep", "wellness", "vo2", "predictions", "priorLoads", "notes", "garminLoad")
    rows = {name: [{**row, **{key: moved(row[key]) for key in ("date", "createdAt") if row.get(key)}} for row in sample.get(name) or []] for name in dated}
    return {**sample, "asOf": day.isoformat(), **{name: [row for row in found if row["date"] <= day.isoformat()] for name, found in rows.items()}}


def demo_store(overlay: Path | None = None, last_day: date | None = None) -> JsonStore:
    path = overlay or (V2_ROOT / "backend" / "data" / "demo-overlay.json")
    sample = load_sample()
    return JsonStore(path, sample=True, base_payload=ending_on(sample, last_day) if last_day else sample)


def file_live_store(path: Path | None = None) -> JsonStore:
    return JsonStore(path or (V2_ROOT / "backend" / "data" / "live.json"), sample=False)


def stamp() -> str:
    return _now()
