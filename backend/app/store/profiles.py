"""UID-bound profile records. Never falls back to the legacy global athlete document.

The training/sync store remains single-owner behind the exact-email allowlist.
This module isolates profiles only; it is not permission to enable multi-user access.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

from pydantic import ValidationError

from app.domain.athlete import merge_athlete
from app.domain.profile import SettingsPatch
from app.store.memory import JsonStore, _write_private_json, stamp


_WINDOWS = os.name == "nt"


@contextmanager
def _profile_lock(path: Path):
    # A stable companion file is never replaced or removed. All local writers
    # lock this same file while reading, merging and publishing the JSON.
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if _WINDOWS:
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            try:
                # Windows byte-range locks may extend beyond EOF. Materialize
                # the byte only after acquisition to avoid racing another owner.
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


class ProfileExists(Exception):
    pass


class ProfileInvalid(ValueError):
    pass


def profile_key(owner: str) -> str:
    if not isinstance(owner, str) or not owner or len(owner) > 128:
        raise ValueError("A verified user identity is required.")
    return sha256(owner.encode("utf-8")).hexdigest()


def _known(athlete: dict) -> dict:
    """The saved athlete, without fields only a newer version of the app knows. Going back a
    version must never lock anyone out. Anything else wrong with the record still raises."""
    try:
        SettingsPatch.model_validate(athlete)
        return athlete
    except ValidationError as error:
        newer = [item["loc"] for item in error.errors() if item["type"] == "extra_forbidden"]
        if not newer:
            raise
    known = deepcopy(athlete)
    for *path, field in newer:
        place = known
        for step in path:
            place = place[step]
        del place[field]
    SettingsPatch.model_validate(known)
    return known


class ProfileStore:
    def __init__(self, training_store):
        self.training_store = training_store
        self.db = getattr(training_store, "db", None)

    def _path(self, owner: str) -> Path:
        if not isinstance(self.training_store, JsonStore):
            raise RuntimeError("Profile persistence is not configured.")
        folder = self.training_store.path.parent / "profiles"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        return folder / (profile_key(owner) + ".json")

    def _ref(self, owner: str):
        return self.db.collection("profiles").document(profile_key(owner))

    def _saved(self, owner: str) -> dict | None:
        profile_key(owner)
        if self.db is not None:
            result = self._ref(owner).get()
            return result.to_dict() if result.exists else None
        path = self._path(owner)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def read(self, owner: str) -> dict | None:
        record = self._saved(owner)
        if record is None:
            return None
        if not isinstance(record, dict) or record.get("schemaVersion") != 1 or not isinstance(record.get("athlete"), dict):
            raise RuntimeError("Profile record is not valid.")
        return deepcopy({**record, "athlete": _known(record["athlete"])})

    @staticmethod
    def _record(previous: dict | None, patch: dict) -> dict:
        if previous is not None:
            if not isinstance(previous, dict) or previous.get("schemaVersion") != 1 or not isinstance(previous.get("athlete"), dict):
                raise RuntimeError("Profile record is not valid.")
            _known(previous["athlete"])
        athlete = merge_athlete({**((previous or {}).get("athlete") or {}), **patch})
        races = athlete.get("races") or []
        ids = [race["id"] for race in races]
        if len(ids) != len(set(ids)):
            raise ProfileInvalid("Race IDs must be unique.")
        primary = athlete.get("primaryRaceId")
        if primary and primary not in ids:
            if patch.get("primaryRaceId"):
                raise ProfileInvalid("Primary race must be in the race list.")
            athlete["primaryRaceId"] = None
        now = stamp()
        return {"schemaVersion": 1, "athlete": athlete,
                "createdAt": (previous or {}).get("createdAt") or now, "updatedAt": now}

    def update(self, owner: str, patch: dict, *, create_only: bool = False) -> dict:
        # Only verified request identity selects the document. Merge against the
        # latest committed record, so concurrent edits cannot erase an import.
        profile_key(owner)
        SettingsPatch.model_validate(patch)
        if self.db is not None:
            from google.api_core.exceptions import AlreadyExists, FailedPrecondition, NotFound
            from google.cloud.firestore_v1 import LastUpdateOption
            ref = self._ref(owner)
            for _ in range(5):
                snapshot = ref.get()
                previous = snapshot.to_dict() if snapshot.exists else None
                if create_only and previous is not None:
                    raise ProfileExists()
                record = self._record(previous, patch)
                try:
                    if previous is None:
                        ref.create(record)
                    else:
                        ref.update(record, option=LastUpdateOption(snapshot.update_time))
                    return deepcopy(record)
                except AlreadyExists as exc:
                    if create_only:
                        raise ProfileExists() from exc
                    # Another writer created the absent record. Re-read/merge.
                except (FailedPrecondition, NotFound):
                    # Compare-and-swap failed without a write. Re-read/merge.
                    pass
            raise RuntimeError("Profile changed concurrently; retry the edit.")
        else:
            # Lock across processes on POSIX and Windows. Atomic replacement
            # ensures readers never observe partially written profile JSON.
            path = self._path(owner)
            with _profile_lock(path.with_suffix(".lock")):
                previous = self._saved(owner)
                if create_only and previous is not None:
                    raise ProfileExists()
                record = self._record(previous, patch)
                _write_private_json(path, record)
                return deepcopy(record)
