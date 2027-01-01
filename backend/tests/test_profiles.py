"""Synthetic identities only. Profiles are isolated without enabling extra users."""
from copy import deepcopy
import json
import sys
import types

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.store.memory import JsonStore
from app.store.profiles import ProfileStore, ProfileExists, profile_key


@pytest.fixture
def profile_client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "owner@example.test")
    monkeypatch.setenv("AUTH_PROXY", "direct")
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    admin = types.ModuleType("firebase_admin")
    admin._apps = [object()]
    def verify(token, *, check_revoked):
        assert check_revoked is True
        if token == "revoked": raise ValueError("not accepted")
        claims = {"uid": token, "email": "owner@example.test", "email_verified": True,
                  "firebase": {"sign_in_provider": "google.com"}}
        if token == "no-uid": claims.pop("uid")
        if token == "other-email": claims["email"] = "someone@example.test"
        return claims
    admin.auth = types.SimpleNamespace(verify_id_token=verify)
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", admin.auth)
    store = JsonStore(tmp_path / "training.json", sample=False,
                      base_payload={"athlete": {"name": "Legacy marker", "currentAge": 55, "goalMarathonSeconds": 18000}})
    return TestClient(create_app(store)), store


def auth(uid="user-a"):
    return {"Authorization": "Bearer " + uid}


def test_missing_uid_and_unapproved_accounts_fail_before_profile_storage(profile_client):
    client, store = profile_client
    for token, status in [(None, 401), ("revoked", 401), ("no-uid", 403), ("other-email", 403)]:
        response = client.get("/api/profile", headers=auth(token) if token else {})
        assert response.status_code == status
        assert response.headers["cache-control"] == "no-store, private"
    assert not (store.path.parent / "profiles").exists()


def test_absent_profile_never_falls_back_to_legacy_data(profile_client):
    client, store = profile_client
    for path in ["/api/profile", "/api/settings"]:
        response = client.get(path, headers=auth())
        assert response.status_code == 200
        assert response.json()["athlete"]["name"] == ""
        assert response.json()["athlete"]["currentAge"] is None
        assert "Legacy marker" not in response.text
    assert store.snapshot().athlete["name"] == "Legacy marker"


def test_profile_roundtrip_is_uid_scoped_and_does_not_modify_global_training(profile_client):
    client, store = profile_client
    for uid, name, age in [("user-a", "Synthetic A", 40), ("user-b", "Synthetic B", 50)]:
        response = client.put("/api/settings", headers=auth(uid), json={"name": name, "currentAge": age, "goalMarathonSeconds": 14400})
        assert response.status_code == 200
        assert response.json()["athlete"]["name"] == name
    assert client.get("/api/settings", headers=auth()).json()["athlete"]["name"] == "Synthetic A"
    assert client.get("/api/settings?owner=user-a", headers=auth("user-b")).json()["athlete"]["name"] == "Synthetic B"
    assert client.get("/api/profile", headers=auth("user-c")).json()["exists"] is False
    assert store.snapshot().athlete["name"] == "Legacy marker"
    reopened = ProfileStore(JsonStore(store.path, sample=False))
    assert reopened.read("user-a")["athlete"]["name"] == "Synthetic A"
    assert reopened.read("user-b")["athlete"]["name"] == "Synthetic B"
    assert all(path.stat().st_mode & 0o077 == 0 for path in (store.path.parent / "profiles").glob("*.json"))


def test_import_creates_only_and_never_overwrites_or_claims_legacy(profile_client):
    client, _ = profile_client
    payload = {"schemaVersion": 1, "athlete": {"name": "Imported synthetic", "currentAge": 45, "goalMarathonSeconds": 14400}}
    response = client.post("/api/profile/import", headers=auth(), json=payload)
    assert response.status_code == 200 and response.json()["imported"] is True
    client.put("/api/settings", headers=auth(), json={"name": "Edited synthetic"})
    response = client.post("/api/profile/import", headers=auth(), json=payload)
    assert response.status_code == 409
    assert client.get("/api/profile", headers=auth()).json()["athlete"]["name"] == "Edited synthetic"
    assert client.get("/api/profile", headers=auth("user-b")).json()["exists"] is False


@pytest.mark.parametrize("payload", [
    {"schemaVersion": 1, "owner": "another-user", "athlete": {"name": "private-marker"}},
    {"schemaVersion": 1, "athlete": {"uid": "another-user", "name": "private-marker"}},
    {"schemaVersion": 2, "athlete": {"name": "private-marker"}},
    {"schemaVersion": 1, "athlete": {"currentAge": -1, "name": "private-marker"}},
    {"schemaVersion": 1, "athlete": {"bqTargets": {"arbitrary": 15000}}},
    {"schemaVersion": 1, "athlete": {"timezone": "not-a-zone"}},
])
def test_import_schema_rejects_ownership_and_invalid_values_without_echo(profile_client, payload):
    client, _ = profile_client
    response = client.post("/api/profile/import", headers=auth(), json=payload)
    assert response.status_code == 400
    assert "private-marker" not in response.text
    assert client.get("/api/profile", headers=auth()).json()["exists"] is False


def test_import_body_limit_and_explicit_null_clears(profile_client):
    client, _ = profile_client
    response = client.post("/api/profile/import", headers=auth(), content=b'x' * 32769)
    assert response.status_code == 413
    client.put("/api/settings", headers=auth(), json={"name": "Synthetic", "currentAge": 42, "goalMarathonSeconds": 14400})
    cleared = client.put("/api/settings", headers=auth(), json={"name": None, "currentAge": None, "goalMarathonSeconds": None}).json()["athlete"]
    assert cleared["name"] == "" and cleared["currentAge"] is None and cleared["goalMarathonSeconds"] is None
    response = client.put("/api/settings", headers=auth(), json={"owner": "private-marker"})
    assert response.status_code == 422 and "private-marker" not in response.text


def test_firestore_profiles_are_dedicated_hashed_documents_and_import_is_atomic():
    from google.api_core.exceptions import AlreadyExists
    records = {("settings", "athlete"): {"name": "Legacy marker"}}
    class Doc:
        def __init__(self, key): self.key = key
        def get(self): return self
        @property
        def exists(self): return self.key in records
        def to_dict(self): return deepcopy(records.get(self.key))
        def set(self, value): records[self.key] = deepcopy(value)
        def create(self, value):
            if self.exists: raise AlreadyExists("exists")
            self.set(value)
    class DB:
        def collection(self, name): return types.SimpleNamespace(document=lambda key: Doc((name, key)))
    store = ProfileStore(types.SimpleNamespace(db=DB()))
    store.update("uid-a", {"name": "A"}, create_only=True)
    store.update("uid-b", {"name": "B"}, create_only=True)
    with pytest.raises(ProfileExists): store.update("uid-a", {"name": "Overwrite"}, create_only=True)
    assert records[("profiles", profile_key("uid-a"))]["athlete"]["name"] == "A"
    assert records[("profiles", profile_key("uid-b"))]["athlete"]["name"] == "B"
    assert records[("settings", "athlete")] == {"name": "Legacy marker"}
    assert store.read("uid-c") is None


def test_primary_race_is_validated_against_merged_profile(profile_client):
    client, _ = profile_client
    race = {"id": "race-a", "name": "Synthetic race", "date": "2027-01-01", "distanceKm": 5}
    assert client.put("/api/settings", headers=auth(), json={"races": [race]}).status_code == 200
    assert client.put("/api/settings", headers=auth(), json={"primaryRaceId": "race-a"}).status_code == 200
    assert client.put("/api/settings", headers=auth(), json={"primaryRaceId": "missing"}).status_code == 400
    assert client.get("/api/profile", headers=auth()).json()["athlete"]["primaryRaceId"] == "race-a"
    cleared = client.put("/api/settings", headers=auth(), json={"races": None})
    assert cleared.status_code == 200 and cleared.json()["athlete"]["primaryRaceId"] is None
    assert client.post("/api/profile/import", headers=auth("user-b"), json={"schemaVersion": 1, "athlete": {"primaryRaceId": "missing"}}).status_code == 400


class ConcurrentFirestore:
    """Snapshot versions and deterministic competing writes, without network."""
    def __init__(self):
        self.record, self.version, self.before_write, self.failures = None, 0, None, 0

    def collection(self, name):
        assert name == "profiles"
        return types.SimpleNamespace(document=lambda key: self)

    def get(self):
        data, version = deepcopy(self.record), self.version
        return types.SimpleNamespace(exists=data is not None, to_dict=lambda: data, update_time=version)

    def competing_write(self):
        callback, self.before_write = self.before_write, None
        if callback:
            callback()

    def create(self, value):
        from google.api_core.exceptions import AlreadyExists
        self.competing_write()
        if self.record is not None:
            raise AlreadyExists("synthetic conflict")
        self.record, self.version = deepcopy(value), self.version + 1

    def update(self, value, *, option):
        from google.api_core.exceptions import FailedPrecondition, NotFound
        self.competing_write()
        if self.record is None:
            raise NotFound("synthetic deletion")
        if option._last_update_time != self.version or self.failures:
            self.failures = max(0, self.failures - 1)
            raise FailedPrecondition("synthetic conflict")
        self.record, self.version = deepcopy(value), self.version + 1


def test_firestore_settings_save_remerges_after_concurrent_import():
    db = ConcurrentFirestore()
    store = ProfileStore(types.SimpleNamespace(db=db))
    db.before_write = lambda: store.update("uid-a", {"name": "Imported", "currentAge": 42}, create_only=True)
    result = store.update("uid-a", {"goalMarathonSeconds": 14400})
    assert result["athlete"]["name"] == "Imported"
    assert result["athlete"]["currentAge"] == 42
    assert result["athlete"]["goalMarathonSeconds"] == 14400


def test_firestore_concurrent_settings_edits_preserve_both_patches():
    db = ConcurrentFirestore()
    store = ProfileStore(types.SimpleNamespace(db=db))
    store.update("uid-a", {"name": "Initial"})
    db.before_write = lambda: store.update("uid-a", {"currentAge": 42})
    result = store.update("uid-a", {"goalMarathonSeconds": 14400})
    assert result["athlete"]["currentAge"] == 42
    assert result["athlete"]["goalMarathonSeconds"] == 14400
    db.failures = 5
    with pytest.raises(RuntimeError, match="concurrently"):
        store.update("uid-a", {"name": "Not saved"})
    assert store.read("uid-a")["athlete"]["name"] == "Initial"


def test_firestore_import_loses_creation_race_without_overwriting():
    db = ConcurrentFirestore()
    store = ProfileStore(types.SimpleNamespace(db=db))
    db.before_write = lambda: store.update("uid-a", {"name": "Winning edit"})
    with pytest.raises(ProfileExists):
        store.update("uid-a", {"name": "Losing import"}, create_only=True)
    assert store.read("uid-a")["athlete"]["name"] == "Winning edit"


def test_local_concurrent_import_and_edit_are_serialized(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import app.store.profiles as profiles_module
    training = JsonStore(tmp_path / "training.json", sample=False)
    importer, editor = ProfileStore(training), ProfileStore(training)
    entered, release = threading.Event(), threading.Event()
    original = profiles_module._write_private_json
    def delayed_write(path, record):
        if record["athlete"]["name"] == "Imported" and record["athlete"]["currentAge"] is None:
            entered.set()
            assert release.wait(5)
        original(path, record)
    monkeypatch.setattr(profiles_module, "_write_private_json", delayed_write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        imported = pool.submit(importer.update, "uid-a", {"name": "Imported"}, create_only=True)
        assert entered.wait(5)
        assert editor.read("uid-a") is None
        edited = pool.submit(editor.update, "uid-a", {"currentAge": 42})
        release.set()
        imported.result(timeout=5)
        result = edited.result(timeout=5)
    assert result["athlete"]["name"] == "Imported"
    assert result["athlete"]["currentAge"] == 42
    with pytest.raises(ProfileExists):
        importer.update("uid-a", {"name": "Overwrite"}, create_only=True)


def test_firestore_uncertain_import_outcome_is_not_retried():
    from google.api_core.exceptions import DeadlineExceeded
    db = ConcurrentFirestore()
    store = ProfileStore(types.SimpleNamespace(db=db))
    original_create = db.create
    calls = []
    def uncertain_create(record):
        calls.append(1)
        original_create(record)
        raise DeadlineExceeded("synthetic uncertain response")
    db.create = uncertain_create
    with pytest.raises(DeadlineExceeded):
        store.update("uid-a", {"name": "Saved once"}, create_only=True)
    assert len(calls) == 1
    assert store.read("uid-a")["athlete"]["name"] == "Saved once"
    with pytest.raises(ProfileExists):
        store.update("uid-a", {"name": "Retry"}, create_only=True)
    assert len(calls) == 1


def test_windows_lock_adapter_uses_same_file_byte_and_releases_on_error(tmp_path, monkeypatch):
    """Mock msvcrt protocol only; this is not a Windows integration test."""
    import os
    import app.store.profiles as profiles_module
    events = []
    held = set()
    fake = types.ModuleType("msvcrt")
    fake.LK_LOCK, fake.LK_UNLCK = 1, 2
    def locking(fd, mode, length):
        info = os.fstat(fd)
        identity = (info.st_dev, info.st_ino)
        assert os.lseek(fd, 0, os.SEEK_CUR) == 0
        assert length == 1
        events.append((identity, mode, length))
        if mode == fake.LK_LOCK:
            assert identity not in held
            held.add(identity)
        else:
            assert identity in held
            held.remove(identity)
    fake.locking = locking
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    monkeypatch.setattr(profiles_module, "_WINDOWS", True)
    training = JsonStore(tmp_path / "training.json", sample=False)
    importer, editor = ProfileStore(training), ProfileStore(training)
    original_write = profiles_module._write_private_json
    def guarded_write(path, record):
        assert len(held) == 1
        original_write(path, record)
    monkeypatch.setattr(profiles_module, "_write_private_json", guarded_write)
    importer.update("uid-a", {"name": "Imported"}, create_only=True)
    editor.update("uid-a", {"currentAge": 42})
    with pytest.raises(ProfileExists):
        importer.update("uid-a", {"name": "Rejected"}, create_only=True)
    assert not held
    assert len({event[0] for event in events}) == 1
    assert [event[1] for event in events] == [fake.LK_LOCK, fake.LK_UNLCK] * 3
    assert (tmp_path / "profiles" / (profile_key("uid-a") + ".lock")).read_bytes() == b"\0"
    assert editor.read("uid-a")["athlete"]["name"] == "Imported"
    assert editor.read("uid-a")["athlete"]["currentAge"] == 42


def test_going_back_a_version_never_locks_the_athlete_out(profile_client):
    """A newer version may have saved fields this one doesn't know, before someone went back."""
    client, store = profile_client
    race = {"id": "r1", "name": "Synthetic Race", "date": "2030-04-20", "distanceKm": 42.195, "legs": [{"sport": "running", "distanceKm": 10}]}
    assert client.put("/api/settings", headers=auth(), json={"name": "Synthetic", "races": [race]}).status_code == 200
    path = store.path.parent / "profiles" / (profile_key("user-a") + ".json")
    record = json.loads(path.read_text(encoding="utf-8"))
    record["athlete"]["futureTop"] = 1
    record["athlete"]["races"][0]["futureRace"] = {"a": 1}
    record["athlete"]["races"][0]["legs"][0]["futureLeg"] = None
    path.write_text(json.dumps(record), encoding="utf-8")

    for route in ("/api/profile", "/api/settings", "/api/today"):
        response = client.get(route, headers=auth())
        assert response.status_code == 200 and "future" not in response.text
    # What this version read, it can also save, and an unrelated edit keeps the newer race details.
    shown = client.get("/api/profile", headers=auth()).json()["athlete"]
    assert client.put("/api/settings", headers=auth(), json={"name": "Renamed"}).status_code == 200
    assert json.loads(path.read_text(encoding="utf-8"))["athlete"]["races"][0]["futureRace"] == {"a": 1}
    assert client.put("/api/settings", headers=auth(), json={"races": shown["races"]}).status_code == 200

    # A record that is wrong in any other way still stops, newer fields or not.
    record["athlete"]["races"][0]["distanceKm"] = -1
    path.write_text(json.dumps(record), encoding="utf-8")
    assert client.get("/api/today", headers=auth()).status_code == 503


def test_a_course_that_was_taken_off_leaves_nothing_behind(profile_client):
    client, store = profile_client
    course = {"distanceKm": 42.2, "heightsM": [float(n % 9) for n in range(40)]}
    leg = {"sport": "running", "distanceKm": 42.2, "course": course}
    race = {"id": "r1", "name": "Synthetic Race", "date": "2030-04-20", "distanceKm": 42.195, "course": course, "legs": [leg]}
    path = store.path.parent / "profiles" / (profile_key("user-a") + ".json")
    assert client.put("/api/settings", headers=auth(), json={"races": [race]}).status_code == 200
    assert path.read_text(encoding="utf-8").count("heightsM") == 2
    race["course"] = leg["course"] = None
    assert client.put("/api/settings", headers=auth(), json={"races": [race]}).status_code == 200
    assert "course" not in path.read_text(encoding="utf-8")
