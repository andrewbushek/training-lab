"""Note tombstones persist in every store without touching other fields."""

from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.services.views import notes_view
from app.store.firestore import FirestoreStore
from app.store.memory import JsonStore


class MemoryFirestore:
    """Only the document operations used by note writes and snapshots."""

    def __init__(self):
        self.documents = {}

    def collection(self, name):
        database = self

        class Document:
            def __init__(self, identifier):
                self.key = (name, identifier)

            @property
            def exists(self):
                return self.key in database.documents

            def get(self):
                return self

            def to_dict(self):
                return deepcopy(database.documents.get(self.key))

            def create(self, value):
                from google.api_core.exceptions import AlreadyExists
                if self.exists:
                    raise AlreadyExists("Exists")
                self.set(value)

            def set(self, value):
                database.documents[self.key] = deepcopy(value)

        class Collection:
            def document(self, identifier):
                return Document(identifier)

            def stream(self):
                return [Document(identifier) for collection, identifier in database.documents
                        if collection == name]

        return Collection()


@pytest.fixture(params=["json_demo", "json_live", "firestore"])
def note_store(request, tmp_path):
    if request.param != "firestore":
        return JsonStore(tmp_path / "notes.json", sample=request.param == "json_demo")
    store = FirestoreStore.__new__(FirestoreStore)
    store.db, store._cache, store._cached_at = MemoryFirestore(), None, 0
    return store


def reload_store(store):
    if isinstance(store, JsonStore):
        return JsonStore(store.path, sample=store.sample)
    fresh = FirestoreStore.__new__(FirestoreStore)
    fresh.db, fresh._cache, fresh._cached_at = store.db, None, 0
    return fresh


def test_note_delete_persists_and_can_be_repeated_or_reversed(note_store):
    note = {"id": "health-entry", "kind": "meal", "title": "Breakfast",
            "body": "Synthetic meal", "starred": True, "deleted": False,
            "data": {"proteinG": 25}, "createdAt": "2026-11-07T08:00:00Z"}
    note_store.add_note(deepcopy(note))
    assert notes_view(note_store.snapshot())["notes"] == [note]

    for _ in range(2):
        updated = note_store.update_note(note["id"], {"deleted": True})
        assert updated == {**note, "deleted": True}
        if isinstance(note_store, FirestoreStore):
            assert note_store._cache is None
        assert notes_view(note_store.snapshot())["notes"] == []
        fresh = reload_store(note_store)
        assert fresh.snapshot().notes == [{**note, "deleted": True}]
        assert notes_view(fresh.snapshot())["notes"] == []

    restored = note_store.update_note(note["id"], {"deleted": False})
    assert restored == note
    assert notes_view(reload_store(note_store).snapshot())["notes"] == [note]


def test_note_patches_preserve_tombstones_and_ignore_uneditable_fields(note_store):
    note = {"id": "health-entry", "kind": "meal", "body": "Original",
            "starred": True, "deleted": True, "data": {"proteinG": 25}}
    note_store.add_note(deepcopy(note))
    expected = {**note, "body": "Edited", "starred": False}
    updated = note_store.update_note(note["id"], {
        "body": "Edited", "starred": False, "id": "replaced", "data": {},
    })
    assert updated == expected
    assert reload_store(note_store).snapshot().notes == [expected]
    assert note_store.update_note("missing", {"deleted": True}) is None
    assert reload_store(note_store).snapshot().notes == [expected]


def test_health_delete_api_survives_store_reload(note_store, monkeypatch):
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("AUTH_PROXY", "direct")
    client = TestClient(create_app(note_store))
    response = client.post("/api/health-log", json={
        "kind": "meal", "title": "Breakfast", "occurredAt": "2026-11-07T08:00:00Z",
        "notes": "Synthetic meal", "proteinG": 25,
    })
    assert response.status_code == 200
    entry = response.json()
    assert any(note["id"] == entry["id"] for note in client.get("/api/notes").json()["notes"])

    deleted = client.patch(f"/api/notes/{entry['id']}", json={"deleted": True})
    assert deleted.status_code == 200
    assert deleted.json() == {**entry, "deleted": True}
    fresh = reload_store(note_store)
    assert fresh.snapshot().notes == [{**entry, "deleted": True}]
    reopened = TestClient(create_app(fresh))
    assert reopened.get("/api/notes").json()["notes"] == []
    assert reopened.patch("/api/notes/missing", json={"deleted": True}).status_code == 404


def test_create_once_retains_original_even_after_retry(note_store):
    note={"id":"meal-stable-id","title":"Original","data":{"calories":500}}
    assert note_store.create_note_once(note)==note
    assert note_store.create_note_once({**note,"title":"Replacement"})==note
    assert len([n for n in note_store.snapshot().notes if n["id"]==note["id"]])==1
