"""API behavior for demo mode and the Garmin client contract."""

import base64
import json
import logging
import sys
import types
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app.garmin.client import (
    TOKEN_URL,
    BearerToken,
    PersonalApiClient,
    key_fingerprint,
    parse_token_response,
)
from app.main import create_app
from app.store.memory import demo_store


def _jwt(exp: int) -> str:
    def segment(payload: dict) -> str:
        raw = json.dumps(payload).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{segment({'alg': 'none'})}.{segment({'exp': exp})}.sig"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("GARMIN_PERSONAL_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.delenv("GCP_PROJECT", raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    store = demo_store(tmp_path / "overlay.json")
    return TestClient(create_app(store))


def test_demo_today_is_a_command_center(client):
    response = client.get("/api/today")
    assert response.status_code == 200
    body = response.json()
    assert body["meta"]["sample"] is True
    assert body["meta"]["mode"] == "demo"
    assert body["goals"]["goalSeconds"] == 14400
    assert body["goals"]["prSeconds"] == 15000
    assert body["headline"]
    assert body["session"]["sport"] in {"running", "cycling", "rest"}
    assert body["load"]["ctl"] > 0
    text = json.dumps(body).lower()
    assert "password" not in text
    assert "apikey" not in text
    assert "garmin_personal_api_key" not in text


def test_activity_detail_has_course_and_splits(client):
    listing = client.get("/api/activities?sport=running")
    assert listing.status_code == 200
    long_run = next(row for row in listing.json()["activities"] if "fast finish" in row["name"].lower())
    detail = client.get(f"/api/activities/{long_run['id']}")
    assert detail.status_code == 200
    activity = detail.json()["activity"]
    assert len(activity["splits"]) >= 20
    assert len(activity["polyline"]) >= 20
    assert activity["weatherSentence"]
    assert activity["similar"]
    assert "—" not in json.dumps(detail.json())


def test_demo_sync_does_not_call_garmin(client):
    response = client.post("/api/sync")
    assert response.status_code == 200
    body = response.json()
    assert body["sample"] is True
    assert body["live"] is False
    assert "Live Garmin is not connected" in body["message"]
    assert "apikey" not in response.text.lower()


def test_settings_roundtrip_allows_editable_name(client):
    saved = client.put("/api/settings", json={"goalTime": "2:48:30", "name": "Someone Else"})
    assert saved.status_code == 200
    athlete = saved.json()["athlete"]
    assert athlete["name"] == "Someone Else"
    assert athlete["goalMarathonSeconds"] == 2 * 3600 + 48 * 60 + 30
    again = client.get("/api/settings")
    assert again.json()["athlete"]["goalMarathonSeconds"] == athlete["goalMarathonSeconds"]


def test_token_exchange_header_and_logs_do_not_leak_the_key(caplog):
    secret = "unit-test-key-not-a-real-garmin-secret"
    token = _jwt(2_000_000_000)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL(TOKEN_URL)
        assert request.headers["Authorization"] == f"ApiKey {secret}"
        return httpx.Response(200, text=token)

    transport = httpx.MockTransport(handler)
    with caplog.at_level(logging.INFO):
        with PersonalApiClient(httpx.Client(transport=transport)) as api:
            parsed = api.obtain_token(secret)
    assert isinstance(parsed, BearerToken)
    assert parsed.access_token == token
    assert secret not in caplog.text
    assert token not in caplog.text
    assert key_fingerprint(secret) != secret
    assert parse_token_response(token).expires_at == 2_000_000_000


def test_someone_trying_the_app_sees_training_up_to_today(tmp_path):
    day = date(2027, 3, 3)
    fixed, moved = demo_store(tmp_path / "fixed.json").snapshot(), demo_store(tmp_path / "moved.json", day).snapshot()
    assert moved.as_of == moved.activities[-1]["date"] == "2027-03-03"
    later = day - date.fromisoformat(fixed.activities[-1]["date"])
    for name in ("activities", "sleep", "wellness", "vo2", "predictions", "prior_loads", "notes"):
        before, after = getattr(fixed, name), getattr(moved, name)
        expected = [(date.fromisoformat(row["date"]) + later).isoformat() for row in before]
        assert [row["date"] for row in after] == [each for each in expected if each <= "2027-03-03"] and len(before) - len(after) <= 1
        assert all({**old, "date": 0, "createdAt": 0} == {**new, "date": 0, "createdAt": 0} for old, new in zip(before, after))
    today = TestClient(create_app(demo_store(tmp_path / "app.json", day))).get("/api/today?clientDay=2027-03-03&clientTimezone=UTC").json()
    assert today["recent"][0]["date"] == "2027-03-03"


def test_sample_block_has_no_forbidden_words():
    from app.store.memory import SAMPLE_PATH

    text = SAMPLE_PATH.read_text(encoding="utf-8")
    lowered = text.lower()
    assert "password" not in lowered
    assert "—" not in text


def test_auth_required_protects_meta_and_health_data(client, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/meta").status_code == 401
    assert client.get("/api/today").status_code == 401
    assert client.post("/api/sync").status_code == 401


def _fake_firebase(monkeypatch, claims):
    def verify(token, *, check_revoked):
        assert check_revoked is True
        return claims

    auth = types.SimpleNamespace(verify_id_token=verify)
    admin = types.ModuleType("firebase_admin")
    admin._apps = [object()]
    admin.auth = auth
    admin.initialize_app = lambda: None
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", auth)


def test_auth_fails_closed_without_allowed_email(client, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.delenv("ALLOWED_EMAIL", raising=False)
    _fake_firebase(monkeypatch, {"email": "athlete@example.com", "email_verified": True})
    response = client.get("/api/today", headers={"Authorization": "Bearer valid"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Authentication is not configured."


def test_auth_requires_verified_allowlisted_email(client, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")

    _fake_firebase(monkeypatch, {"email": "other@example.com", "email_verified": True})
    assert client.get("/api/today", headers={"Authorization": "Bearer valid"}).status_code == 403

    _fake_firebase(monkeypatch, {"email": "athlete@example.com", "email_verified": False})
    assert client.get("/api/today", headers={"Authorization": "Bearer valid"}).status_code == 403

    _fake_firebase(monkeypatch, {"uid": "synthetic-athlete", "email": "Athlete@Example.com", "email_verified": True, "firebase": {"sign_in_provider": "google.com"}})
    assert client.get("/api/today", headers={"Authorization": "Bearer valid"}).status_code == 200
