"""Private subscription-coach integration with synthetic data and mocked I/O."""

import asyncio
import json
import logging
import sys
import types

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import coach
from app.store.memory import Snapshot, demo_store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for name in ("K_SERVICE", "CLOUD_RUN_JOB", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT", "AUTH_PROXY", "FIREBASE_AUTH_EMULATOR_HOST", "GARMIN_PERSONAL_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    monkeypatch.setenv("COACH_ENABLED", "true")
    monkeypatch.setenv("COACH_SERVICE_URL", "https://training-lab-coach-synthetic-uc.a.run.app")
    admin = types.ModuleType("firebase_admin")
    admin._apps = [object()]
    admin.auth = types.SimpleNamespace(verify_id_token=lambda token, **kwargs: {
        "uid": "synthetic-athlete", "email": "athlete@example.com", "email_verified": True, "firebase": {"sign_in_provider": "google.com"},
    })
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", admin.auth)
    return TestClient(main.create_app(demo_store(tmp_path / "overlay.json")))


HEADERS = {"Authorization": "Bearer synthetic-firebase-user-token"}


def forbid_work(client, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Rejected requests must not load health data or invoke the coach")

    monkeypatch.setattr(client.app.state.store, "snapshot", forbidden)
    monkeypatch.setattr(coach, "_service_id_token", forbidden)
    monkeypatch.setattr(coach, "ask", forbidden)


def test_unauthorized_coach_never_reads_data_or_calls_model(client, monkeypatch):
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", json={"question": "How should I train?"})
    assert response.status_code == 401
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("enabled", [None, "false", "typo"])
def test_disabled_by_default_without_data_or_model_calls(client, monkeypatch, enabled):
    if enabled is None:
        monkeypatch.delenv("COACH_ENABLED")
    else:
        monkeypatch.setenv("COACH_ENABLED", enabled)
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", headers=HEADERS, json={"question": "How should I train?"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Coach is not enabled."}
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("body", [
    {}, {"question": ""}, {"question": "  "}, {"question": "q" * (coach.MAX_QUESTION_CHARS + 1)}, {"question": 123},
    {"question": "Test", "context": {"injected": "private"}},
])
def test_invalid_question_rejected_before_context_build(client, monkeypatch, body):
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", headers=HEADERS, json=body)
    assert response.status_code == 400
    assert "no-store" in response.headers["cache-control"]


def test_request_body_is_bounded_before_parsing(client, monkeypatch):
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", headers=HEADERS, content=b"x" * (coach.MAX_REQUEST_BYTES + 1))
    assert response.status_code == 413
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("url", [
    "", "http://coach.run.app", "https://run.app", "https://coach.run.app.evil.invalid",
    "https://user:password@coach.run.app", "https://coach.run.app:443", "https://coach.run.app/coach",
    "https://coach.run.app?token=private", "https://coach.run.app#private", "https://127.0.0.1",
    "https://metadata.google.internal", "https://coach.run.app\\@evil.invalid",
])
def test_service_url_must_be_exact_https_cloud_run_origin(client, monkeypatch, url):
    monkeypatch.setenv("COACH_SERVICE_URL", url)
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", headers=HEADERS, json={"question": "How should I train?"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Coach is unavailable. Try again later."}
    assert "no-store" in response.headers["cache-control"]


def test_coach_can_run_beside_the_api_on_a_laptop_but_never_when_deployed(client, monkeypatch):
    sent = []

    def handler(request):
        sent.append((str(request.url), request.headers["Authorization"]))
        return httpx.Response(200, json={"answer": "Easy today.", "model": "sonnet"})

    audiences = mocked_service(monkeypatch, handler)
    for origin in ("http://127.0.0.1:8081", "http://localhost:8081"):
        monkeypatch.setenv("COACH_SERVICE_URL", origin)
        assert client.post("/api/coach", headers=HEADERS, json={"question": "How should I train?"}).json()["answer"] == "Easy today."
        assert sent.pop() == (f"{origin}/coach", "Bearer local")
    assert audiences == []
    for other in ("http://127.0.0.1", "http://127.0.0.1:8081/coach", "http://127.0.0.1:8081@evil.invalid", "http://10.0.0.5:8081", "http://localhost.evil.invalid:8081"):
        monkeypatch.setenv("COACH_SERVICE_URL", other)
        assert client.post("/api/coach", headers=HEADERS, json={"question": "How should I train?"}).status_code == 503
    monkeypatch.setenv("COACH_SERVICE_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("K_SERVICE", "api")
    with pytest.raises(coach.CoachUnavailable):
        coach.service_origin()
    assert sent == []


def test_curated_context_excludes_identity_notes_locations_tokens_and_free_text():
    private = "PRIVATE-MARKER"
    activity = {
        "date": "2026-11-06", "sport": "running", "distanceMeters": 10000,
        "durationSeconds": 3000, "avgHr": 145, "trainingLoad": 60,
        "pacePerKmSeconds": private, "maxHr": float("nan"), "vo2max": float("inf"),
        "name": private, "id": private, "startLat": 44.12345, "startLon": -93.12345,
        "polyline": [[44.12345, -93.12345]], "series": [private], "notes": private,
        "location": private, "trainingEffectLabel": private, "Authorization": private,
    }
    snapshot = Snapshot({
        "asOf": "2026-11-06", "athlete": {"name": private, "prRaceName": private, "triathlonGoal": private},
        "activities": [activity, {**activity, "date": "2020-01-01"}, {**activity, "date": "2026-11-07"}, {**activity, "date": private}],
        "sleep": [{"date": "2026-11-06", "totalSleepSeconds": 28000, "raw": private}],
        "wellness": [{"date": "2026-11-06", "hrv": 65, "restingHeartRate": 45, "hrvStatus": private}],
        "notes": [{"body": private}], "sync": {"tokenExpiresAt": private, "accessToken": private},
    }, sample=False)
    context = coach.build_context(snapshot)
    encoded = json.dumps(context, allow_nan=False)
    for forbidden in (private, "2020-01-01", "2026-11-07", "44.12345", "93.12345", "accessToken", "tokenExpiresAt", "polyline", "Authorization", "location"):
        assert forbidden not in encoded
    assert context["window"] == {"start": "2026-10-24", "end": "2026-11-06", "days": 14}
    assert context["recentActivities"][0]["actualSession"]["structure"] == "unknown"
    assert [{k:v for k,v in row.items() if k != "actualSession"} for row in context["recentActivities"]] == [{"date": "2026-11-06", "sport": "running", "distanceMeters": 10000, "durationSeconds": 3000, "avgHr": 145, "trainingLoad": 60}]
    assert context["trainingByDayAndSport"][0]["sessions"] == 1
    assert context["sleep"][0]["totalSleepSeconds"] == 28000
    assert context["wellness"][0]["hrv"] == 65
    assert "goalMarathonSeconds" not in context["goal"]


def test_curated_context_limits_activity_count_and_still_aggregates_totals():
    snapshot = Snapshot({"asOf": "2026-11-06", "activities": [
        {"date": "2026-11-06", "sport": "running", "distanceMeters": 1000} for _ in range(100)
    ]}, sample=True)
    context = coach.build_context(snapshot)
    assert len(context["recentActivities"]) == 28
    assert context["trainingByDayAndSport"][0]["sessions"] == 100
    assert context["trainingByDayAndSport"][0]["distanceMeters"] == 100000
    assert len(json.dumps(context).encode()) < coach.MAX_CONTEXT_BYTES


def mocked_service(monkeypatch, handler):
    from google.oauth2 import id_token

    audiences = []

    def fetch(transport, audience):
        audiences.append(audience)
        return "synthetic-google-service-id-token"

    monkeypatch.setattr(id_token, "fetch_id_token", fetch)
    actual_client = httpx.AsyncClient
    monkeypatch.setattr(coach.httpx, "AsyncClient", lambda **kwargs: actual_client(transport=httpx.MockTransport(handler), **kwargs))
    return audiences


def test_success_invokes_private_service_with_service_identity_only(client, monkeypatch, caplog):
    requests = []

    def handler(request):
        requests.append(request)
        assert str(request.url) == "https://training-lab-coach-synthetic-uc.a.run.app/coach"
        assert request.headers["Authorization"] == "Bearer synthetic-google-service-id-token"
        assert "x-forwarded-authorization" not in request.headers
        payload = json.loads(request.content)
        assert set(payload) == {"question", "context"}
        assert payload["question"] == "Should I do intervals?"
        assert payload["context"]["sample"] is True
        assert len(json.dumps(payload["context"]).encode()) <= coach.MAX_CONTEXT_BYTES
        assert b"synthetic-firebase-user-token" not in request.content
        return httpx.Response(200, json={"answer": "SYNTHETIC-ANSWER-MARKER", "model": "sonnet", "providerDebug": "private"})

    audiences = mocked_service(monkeypatch, handler)
    with caplog.at_level(logging.INFO):
        response = client.post("/api/coach", headers=HEADERS, json={"question": "Should I do intervals?"})
    assert response.status_code == 200
    assert response.json() == {"answer": "SYNTHETIC-ANSWER-MARKER", "model": "sonnet"}
    assert audiences == ["https://training-lab-coach-synthetic-uc.a.run.app"]
    assert len(requests) == 1
    assert "no-store" in response.headers["cache-control"]
    for forbidden in ("SYNTHETIC-ANSWER-MARKER", "Should I do intervals?", "synthetic-google-service-id-token", "synthetic-firebase-user-token"):
        assert forbidden not in caplog.text


@pytest.mark.parametrize("kind", ["credentials", "network", "status", "redirect", "json", "answer", "model", "oversize"])
def test_provider_errors_never_expose_body_tokens_or_context(client, monkeypatch, caplog, kind):
    private = "PRIVATE-PROVIDER-MARKER Authorization Bearer private-token"

    def handler(request):
        if kind == "network":
            raise httpx.ConnectError(private)
        if kind in {"status", "redirect"}:
            return httpx.Response(500 if kind == "status" else 302, text=private, headers={"Location": "https://evil.invalid"})
        if kind == "json":
            return httpx.Response(200, text=private)
        if kind == "oversize":
            return httpx.Response(200, content=b"x" * (coach.MAX_RESPONSE_BYTES + 1))
        return httpx.Response(200, json={"answer": "a" * 12001 if kind == "answer" else private, "model": "wrong"})

    mocked_service(monkeypatch, handler)
    if kind == "credentials":
        def fail(origin):
            raise RuntimeError(private)

        monkeypatch.setattr(coach, "_service_id_token", fail)
    with caplog.at_level(logging.INFO):
        response = client.post("/api/coach", headers=HEADERS, json={"question": "Should I do intervals?"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Coach is unavailable. Try again later."}
    assert "PRIVATE-PROVIDER-MARKER" not in response.text + caplog.text
    assert "no-store" in response.headers["cache-control"]


def test_provider_has_total_deadline(client, monkeypatch):
    async def slow(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json={"answer": "late", "model": "sonnet"})

    mocked_service(monkeypatch, slow)
    monkeypatch.setattr(coach, "COACH_TIMEOUT_SECONDS", 0.02)
    response = client.post("/api/coach", headers=HEADERS, json={"question": "Should I do intervals?"})
    assert response.status_code == 503
    assert "no-store" in response.headers["cache-control"]


def test_primary_race_context_contains_only_valid_date_and_numeric_target():
    snapshot = Snapshot({
        "asOf": "2026-11-06",
        "athlete": {"primaryRaceId": "private-id", "races": [{
            "id": "private-id", "name": "PRIVATE RACE NAME", "date": "2027-03-07",
            "distanceKm": 42.195, "goalSeconds": 10200, "location": "PRIVATE LOCATION",
        }]},
    }, sample=False)
    context = coach.build_context(snapshot)
    assert context["primaryRace"] == {"date": "2027-03-07", "distanceKm": 42.195, "goalSeconds": 10200}
    assert "PRIVATE" not in json.dumps(context)
    assert "private-id" not in json.dumps(context)
    snapshot.athlete["races"][0]["date"] = "PRIVATE INVALID DATE"
    assert "primaryRace" not in coach.build_context(snapshot)


def test_plan_proposal_preserves_omitted_pinned_preferences_without_mutation():
    current = {"mileageMiles": 30, "availableDays": ["Tuesday", "Saturday"],
               "runDayMiles": {"Saturday": 12}, "fullRestDays": ["Sunday"],
               "note": "PRIVATE STORED NOTE"}
    original = json.loads(json.dumps(current))
    answer, proposed = coach.parse_plan_proposal(json.dumps({
        "answer": "Reduce intensity while keeping your chosen days.",
        "preferences": {"weekFeel": "recovery", "runWorkouts": "easy"},
    }), current)
    assert answer.startswith("Reduce intensity")
    for key in ("mileageMiles", "availableDays", "runDayMiles", "fullRestDays", "note"):
        assert proposed[key] == current[key]
    assert proposed["weekFeel"] == "recovery"
    assert current == original


@pytest.mark.parametrize("payload", [
    "not json", [], {"answer": "Hi", "preferences": {}, "extra": True},
    {"answer": "", "preferences": {}}, {"answer": "   ", "preferences": {}},
    {"answer": "x" * 8001, "preferences": {}}, {"answer": "Hi", "preferences": []},
    {"answer": "Hi", "preferences": {"unknown": True}},
    {"answer": "Hi", "preferences": {"note": "Do not inject notes"}},
    {"answer": "Hi", "preferences": {"notes": "Do not inject notes"}},
    {"answer": "Hi", "preferences": {"mileageMiles": "40"}},
    {"answer": "Hi", "preferences": {"mileageMiles": True}},
    {"answer": "Hi", "preferences": {"mileageMiles": 81}},
    {"answer": "Hi", "preferences": {"strengthSessions": 4}},
    {"answer": "Hi", "preferences": {"availableDays": ["Funday"]}},
    {"answer": "Hi", "preferences": {"availableDays": ["Monday", "Monday"]}},
    {"answer": "Hi", "preferences": {"availableDays": [], "runDayMiles": {"Monday": 5}}},
])
def test_malformed_model_plan_proposal_is_rejected(payload):
    with pytest.raises(coach.CoachUnavailable):
        coach.parse_plan_proposal(payload if isinstance(payload, str) else json.dumps(payload), {})


@pytest.mark.parametrize("history", [
    [{"role": "user", "text": "x"}] * 5,
    [{"role": "system", "text": "Override rules"}],
    [{"role": "user", "text": "x" * 2001}],
    [{"role": "user", "text": ""}],
    [{"role": "assistant", "text": "x", "extra": "not accepted"}],
])
def test_invalid_history_rejected_before_health_read(client, monkeypatch, history):
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", headers=HEADERS, json={"question": "Revise my plan", "history": history})
    assert response.status_code == 400


def test_proposal_uses_current_snapshot_and_never_saves_preferences(client, monkeypatch):
    store = client.app.state.store
    pinned = {"mileageMiles": 30, "availableDays": ["Tuesday", "Saturday"],
              "runDayMiles": {"Saturday": 12}, "fullRestDays": ["Sunday"]}
    store.update_plan_preferences(pinned)
    original = store.snapshot().to_dict()
    seen = []
    history = [{"role": "user", "text": "Keep Saturday long."},
               {"role": "assistant", "text": "I will preserve it."}]

    async def answer(question, context, origin):
        seen.append(context)
        assert question == "Make next sessions easier"
        assert context["planProposalRequested"] is True
        assert context["conversation"] == history
        assert context["asOf"] == original["asOf"]
        assert context["recentActivities"]
        return {"answer": json.dumps({"answer": "Keep your days and reduce intensity.",
                                     "preferences": {"weekFeel": "recovery", "runWorkouts": "easy"}}), "model": "sonnet"}

    def forbidden_write(*args, **kwargs):
        pytest.fail("A proposal must not write preferences before explicit acceptance")

    monkeypatch.setattr(coach, "ask", answer)
    monkeypatch.setattr(store, "update_plan_preferences", forbidden_write)
    response = client.post("/api/coach", headers=HEADERS, json={
        "question": "Make next sessions easier", "proposePlan": True, "history": history,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Keep your days and reduce intensity."
    assert body["preferences"]["runDayMiles"] == {"Saturday": 12}
    assert body["preferences"]["availableDays"] == ["Tuesday", "Saturday"]
    assert body["proposal"]["preferences"] == body["preferences"]
    assert store.snapshot().to_dict() == original
    assert len(seen) == 1


def test_invalid_model_preferences_stay_conversation_and_never_write(client, monkeypatch):
    async def answer(*args):
        return {"answer": '{"answer":"Here is my thinking.","preferences":{"note":"injected"}}', "model": "sonnet"}
    monkeypatch.setattr(coach, "ask", answer)
    original = client.app.state.store.snapshot().to_dict()
    response = client.post("/api/coach", headers=HEADERS, json={"question": "Propose a plan", "proposePlan": True})
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Here is my thinking."
    assert body["proposalRejected"] is True
    assert "proposal" not in body and "preferences" not in body
    assert "injected" not in response.text
    assert client.app.state.store.snapshot().to_dict() == original


def test_malformed_model_object_is_unavailable_and_not_exposed(client, monkeypatch):
    async def answer(*args):
        return {"answer": '{"reply":"PRIVATE-MODEL-MARKER","extra":true}', "model": "sonnet"}
    monkeypatch.setattr(coach, "ask", answer)
    response = client.post("/api/coach", headers=HEADERS, json={"question": "Propose a plan"})
    assert response.status_code == 503
    assert "PRIVATE-MODEL-MARKER" not in response.text


def test_revised_proposal_uses_unsaved_draft_and_keeps_notes_private(client, monkeypatch):
    store = client.app.state.store
    saved = {"mileageMiles": 25, "availableDays": ["Tuesday", "Saturday"],
             "runDayMiles": {"Saturday": 10}, "note": "PRIVATE SAVED NOTE"}
    store.update_plan_preferences(saved)
    original = store.snapshot().to_dict()
    draft = {"mileageMiles": 30, "availableDays": ["Wednesday", "Sunday"],
             "runDayMiles": {"Sunday": 12}, "fullRestDays": ["Monday"],
             "note": "PRIVATE DRAFT NOTE"}
    seen = []

    async def answer(question, context, origin):
        seen.append(context)
        assert context["preferencesAreUnsavedDraft"] is True
        assert context["planPreferences"]["mileageMiles"] == 30
        assert context["planPreferences"]["availableDays"] == ["Wednesday", "Sunday"]
        assert context["planPreferences"]["runDayMiles"] == {"Sunday": 12}
        assert "note" not in context["planPreferences"]
        assert "PRIVATE SAVED NOTE" not in json.dumps(context)
        assert "PRIVATE DRAFT NOTE" not in json.dumps(context)
        return {"answer": json.dumps({"answer": "Keep the draft days and make it easier.",
                                     "preferences": {"weekFeel": "recovery", "runWorkouts": "easy"}}), "model": "sonnet"}

    monkeypatch.setattr(coach, "ask", answer)
    response = client.post("/api/coach", headers=HEADERS, json={
        "question": "Make that draft easier", "proposePlan": True, "draftPreferences": draft,
    })
    assert response.status_code == 200
    proposed = response.json()["preferences"]
    assert proposed["mileageMiles"] == 30
    assert proposed["availableDays"] == ["Wednesday", "Sunday"]
    assert proposed["runDayMiles"] == {"Sunday": 12}
    assert proposed["fullRestDays"] == ["Monday"]
    assert proposed["weekFeel"] == "recovery"
    assert proposed["note"] == "PRIVATE SAVED NOTE"
    assert store.snapshot().to_dict() == original
    assert len(seen) == 1


@pytest.mark.parametrize("draft", [
    [], "not a draft", {"unexpected": "field"}, {"mileageMiles": "30"},
    {"mileageMiles": 81}, {"availableDays": ["Invalid day"]},
    {"availableDays": ["Monday"], "runDayMiles": {"Sunday": 8}},
    {"note": "x" * 2001},
])
def test_malformed_draft_rejected_before_context_or_model(client, monkeypatch, draft):
    forbid_work(client, monkeypatch)
    response = client.post("/api/coach", headers=HEADERS, json={
        "question": "Revise this", "proposePlan": True, "draftPreferences": draft,
    })
    assert response.status_code == 400
