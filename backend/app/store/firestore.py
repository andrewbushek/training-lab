"""Firestore cache for a live Cloud Run deploy.

Clients cannot read these documents. Firestore rules deny every browser
request. The service account uses the Admin SDK, which bypasses rules.
"""

from __future__ import annotations

import threading
import time

from app.store.memory import Snapshot, _merge_by_date
from app.garmin.map import activity_patch


def _without_nesting(activity: dict) -> dict:
    """Firestore can't hold a list inside a list, so a route is stored as one run of numbers: x, y, x, y."""
    if not activity.get("polyline"):
        return activity
    return {**{key: value for key, value in activity.items() if key != "polyline"}, "track": [number for point in activity["polyline"] for number in point]}


def _with_route(activity: dict) -> dict:
    track = activity.pop("track", None)
    if track:
        activity["polyline"] = [track[at:at + 2] for at in range(0, len(track) - 1, 2)]
    return activity


class FirestoreStore:
    sample = False

    def __init__(self, project: str):
        from google.cloud import firestore

        self.db = firestore.Client(project=project)

    _snapshot: Snapshot | None = None
    _cached_at = 0.0
    _generation = 0
    _load_lock = threading.Lock()

    # One instance serves this app and every write below clears the cache, so a
    # few minutes is safe. Concurrent requests share one history read instead of
    # each streaming the whole activity collection.
    CACHE_SECONDS = 300

    @property
    def _cache(self) -> Snapshot | None:
        return self._snapshot

    @_cache.setter
    def _cache(self, value: Snapshot | None) -> None:
        if value is None:
            # A write happened: a load already in flight must not be cached.
            self._generation += 1
        self._snapshot = value

    def snapshot(self) -> Snapshot:
        cached = self._snapshot
        if cached and time.time() - self._cached_at < self.CACHE_SECONDS:
            return cached
        with self._load_lock:
            cached = self._snapshot
            if cached and time.time() - self._cached_at < self.CACHE_SECONDS:
                return cached
            return self._load()

    def _load(self) -> Snapshot:
        now = time.time()
        generation = self._generation
        # Legacy settings/athlete is retained for an explicit operator migration,
        # never as a runtime fallback for an authenticated UID.
        athlete = None
        preferences = self._doc("settings", "plan")
        season = self._doc("settings", "season")
        physiology = self._doc("blocks", "physiology")
        sync = self._doc("meta", "sync")
        activities = [_with_route(doc.to_dict()) for doc in self.db.collection("activities").stream()]
        notes = [doc.to_dict() for doc in self.db.collection("notes").stream()]
        notes.sort(key=lambda note: note.get("createdAt") or "", reverse=True)
        payload = {
            "asOf": (sync or {}).get("asOf"),
            "athlete": athlete or {},
            "planPreferences": preferences or {},
            "season": season,
            "activities": activities,
            "sleep": (physiology or {}).get("sleep") or [],
            "wellness": (physiology or {}).get("wellness") or [],
            "vo2": (physiology or {}).get("vo2") or [],
            "predictions": (physiology or {}).get("predictions") or [],
            "priorLoads": (physiology or {}).get("priorLoads") or [],
            "prBuildWeeks": (physiology or {}).get("prBuildWeeks") or [],
            "garminLoad": (physiology or {}).get("garminLoad") or [],
            "notes": notes,
            "sync": sync or {},
        }
        snap = Snapshot(payload, sample=False)
        if generation == self._generation:
            self._snapshot = snap
            self._cached_at = now
        return snap

    def update_athlete(self, patch: dict) -> dict:
        current = self.snapshot().athlete
        from app.domain.athlete import merge_athlete

        merged = merge_athlete({**current, **patch})
        self.db.collection("settings").document("athlete").set(merged)
        self._cache = None
        return merged

    def create_note_once(self, note: dict) -> dict:
        from google.api_core.exceptions import AlreadyExists
        ref = self.db.collection("notes").document(note["id"])
        try:
            ref.create(note)
        except AlreadyExists:
            return ref.get().to_dict()
        self._cache = None
        return note

    def add_note(self, note: dict) -> dict:
        self.db.collection("notes").document(note["id"]).set(note)
        self._cache = None
        return note

    def update_plan_preferences(self, preferences: dict) -> dict:
        self.db.collection("settings").document("plan").set(preferences)
        self._cache = None
        return preferences

    def update_activity(self, activity_id: str, patch: dict) -> bool:
        """Merge fields into one stored activity. A sync never touches these fields."""
        ref = self.db.collection("activities").document(str(activity_id))
        if not ref.get().exists:
            return False
        ref.set(patch, merge=True)
        self._cache = None
        return True

    def update_season(self, season: dict) -> dict:
        self.db.collection("settings").document("season").set(season)
        self._cache = None
        return season

    # Small standalone records: the morning brief, the weekly review, the owner
    # pointer and push subscriptions. They are not part of the training
    # snapshot, so reading or writing one never touches its cache.
    def read_extra(self, key: str) -> dict | None:
        return self._doc("extras", key)

    def write_extra(self, key: str, record: dict) -> dict:
        self.db.collection("extras").document(key).set(record)
        return record

    def update_note(self, note_id: str, patch: dict) -> dict | None:
        ref = self.db.collection("notes").document(note_id)
        snap = ref.get()
        if not snap.exists:
            return None
        note = snap.to_dict() or {}
        if "starred" in patch:
            note["starred"] = bool(patch["starred"])
        if "deleted" in patch:
            note["deleted"] = bool(patch["deleted"])
        if "body" in patch and patch["body"] is not None:
            note["body"] = str(patch["body"])
        ref.set(note)
        self._cache = None
        return note

    def merge_pull(self, pulled: dict, summary: dict) -> None:
        batch = self.db.batch()
        count = 0
        for activity in pulled.get("activities") or []:
            ref = self.db.collection("activities").document(str(activity["id"]))
            # Summaries must never erase previously downloaded enrichment.
            batch.set(ref, _without_nesting(activity_patch(activity)), merge=True)
            count += 1
            if count == 400:
                batch.commit()
                batch = self.db.batch()
                count = 0
        if count:
            batch.commit()
        current = self._doc("blocks", "physiology") or {}
        physiology = {
            "sleep": _merge_by_date(current.get("sleep") or [], pulled.get("sleep") or []),
            "wellness": _merge_by_date(current.get("wellness") or [], pulled.get("wellness") or []),
            "vo2": _merge_by_date(current.get("vo2") or [], pulled.get("vo2") or []),
            "predictions": _merge_by_date(current.get("predictions") or [], pulled.get("predictions") or []),
            "priorLoads": current.get("priorLoads") or [],
            "prBuildWeeks": current.get("prBuildWeeks") or [],
            "garminLoad": _merge_by_date(current.get("garminLoad") or [], pulled.get("garminLoad") or []),
        }
        self.db.collection("blocks").document("physiology").set(physiology)
        summary = {**summary, "asOf": pulled.get("end")}
        self.db.collection("meta").document("sync").set(summary)
        self._cache = None

    def save_token(self, access_token: str, expires_at: float, fingerprint: str) -> None:
        self.db.collection("meta").document("garminToken").set(
            {"accessToken": access_token, "expiresAt": expires_at, "fingerprint": fingerprint}
        )

    def read_token(self) -> dict | None:
        return self._doc("meta", "garminToken")

    def _doc(self, collection: str, doc_id: str) -> dict | None:
        snap = self.db.collection(collection).document(doc_id).get()
        if not snap.exists:
            return None
        return snap.to_dict()
