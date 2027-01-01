from fastapi.testclient import TestClient

from app.main import create_app
from app.store.memory import demo_store


def test_health_log_round_trip_and_soft_delete(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    response = client.post("/api/health-log", json={
        "kind": "fueling", "title": "Long-run bottle", "occurredAt": "2026-11-07T08:00:00Z",
        "notes": "Felt steady", "hydrationMl": 650, "activityId": "run-123"
    })
    assert response.status_code == 200
    entry = response.json()
    assert entry["data"]["hydrationMl"] == 650
    assert "calories" in entry["data"] and entry["data"]["calories"] is None
    listed = client.get("/api/notes").json()["notes"]
    assert any(item["id"] == entry["id"] for item in listed)
    assert client.patch(f"/api/notes/{entry['id']}", json={"deleted": True}).status_code == 200
    assert all(item["id"] != entry["id"] for item in client.get("/api/notes").json()["notes"])


def test_health_log_rejects_invalid_activity_identifier(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    response = client.post("/api/health-log", json={
        "kind": "meal", "title": "Breakfast", "occurredAt": "2026-11-07T08:00:00Z",
        "notes": "", "activityId": "private path / not allowed"
    })
    assert response.status_code == 422


def test_triathlon_plan_never_claims_aggregate_running_pace(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.views.forecast", lambda *_: {"status": "available", "paceSlowdownPct": 3, "adjustmentBasis": "Synthetic heat", "message": "Synthetic"})
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    race = {"id": "tri", "name": "70.3", "date": "2027-09-01", "sport": "triathlon",
            "distanceKm": 113, "goalSeconds": 18000,
            "legs": [{"sport": "swimming", "distanceKm": 1.9}, {"sport": "cycling", "distanceKm": 90}, {"sport": "running", "distanceKm": 21.1}]}
    assert client.put("/api/settings", json={"races": [race], "primaryRaceId": "tri"}).status_code == 200
    plan = client.get("/api/plan").json()
    assert "no aggregate running pace" in plan["goalLine"]
    assert plan["weatherPaceGuidance"] is None


def test_meal_save_retry_is_idempotent_and_never_overwrites(tmp_path):
    client = TestClient(create_app(demo_store(tmp_path / "overlay.json")))
    body = {"requestId": "12345678-1234-1234-1234-123456789abc", "kind": "meal", "title": "Sunday lunch", "occurredAt": "2026-11-08T13:00:00-03:00", "calories": 600}
    first = client.post("/api/health-log", json=body)
    assert first.status_code == 200
    assert client.post("/api/health-log", json=body).json() == first.json()
    assert client.post("/api/health-log", json={**body,"title":"Changed"}).status_code == 409
    notes = client.get("/api/notes").json()["notes"]
    assert len([n for n in notes if n["id"] == first.json()["id"]]) == 1
    assert first.json()["date"] == "2026-11-08"
    client.patch("/api/notes/"+first.json()["id"], json={"deleted":True})
    assert client.post("/api/health-log", json=body).json()["deleted"] is True
