"""Morning brief, Sunday review and notifications. Synthetic data and mocked services only."""

import base64
import json
import sys
import types

import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import coach, digest, push
from app.store.memory import demo_store

SCHEDULER = "training-lab-scheduler@synthetic-project.iam.gserviceaccount.com"
ATHLETE = {"Authorization": "Bearer firebase-user"}
APPLE = "https://web.push.apple.com/synthetic-device-token-0123456789"
KEYS = {"p256dh": "B" + "A" * 86, "auth": "A" * 22}


def scheduler_token(email=SCHEDULER):
    part = lambda data: base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()
    return {"Authorization": f"Bearer {part({'alg': 'RS256'})}.{part({'email': email, 'email_verified': True})}.SIGNATURE_REMOVED_BY_GOOGLE"}


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    for name in ("CLOUD_RUN_JOB", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT", "FIREBASE_AUTH_EMULATOR_HOST", "GARMIN_PERSONAL_API_KEY",
                 "AUTH_PROXY", "SECRET_SOURCE", "STORE", "VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    monkeypatch.setenv("K_SERVICE", "training-lab-api")
    monkeypatch.setenv("SCHEDULER_INVOKER", SCHEDULER)
    monkeypatch.setenv("COACH_ENABLED", "true")
    monkeypatch.setenv("COACH_SERVICE_URL", "https://coach-synthetic-uc.a.run.app")

    def verify(token, *, check_revoked):
        return {"uid": "synthetic-athlete", "email": "athlete@example.com", "email_verified": True, "firebase": {"sign_in_provider": "google.com"}}

    admin = types.ModuleType("firebase_admin")
    admin._apps = [object()]
    admin.auth = types.SimpleNamespace(verify_id_token=verify)
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", admin.auth)
    return TestClient(main.create_app(demo_store(tmp_path / "overlay.json")))


def coach_says(monkeypatch, reply, seen=None):
    async def ask(question, context, origin, path="/coach", timeout_seconds=None, max_answer_chars=12000):
        if seen is not None:
            seen.append({"path": path, "context": context})
        return {"answer": reply if isinstance(reply, str) else json.dumps(reply), "model": "sonnet"}

    monkeypatch.setattr(coach, "ask", ask)


BRIEF = {"headline": "Recovered. Run the session as planned.", "body": "Sleep and Body Battery both read well. Keep the easy miles easy.", "call": "go"}
REVIEW = {"grade": "on-track", "summary": "You ran the week as planned.", "next": "Next week steps up a little.", "preferences": {"weekFeel": "recovery"}}


@pytest.mark.parametrize("path", ["/internal/brief", "/internal/review"])
def test_scheduled_notes_admit_only_the_scheduler(lab, monkeypatch, path):
    coach_says(monkeypatch, BRIEF)
    assert lab.post(path).status_code == 401
    assert lab.post(path, headers=scheduler_token("someone-else@synthetic-project.iam.gserviceaccount.com")).status_code == 403
    assert lab.post(path, headers=ATHLETE).status_code == 401
    monkeypatch.delenv("SCHEDULER_INVOKER")
    assert lab.post(path, headers=scheduler_token()).status_code == 404


def test_brief_waits_for_an_owner_then_is_written_and_shown_today(lab, monkeypatch):
    seen = []
    coach_says(monkeypatch, BRIEF, seen)
    first = lab.post("/internal/brief", headers=scheduler_token())
    assert first.status_code == 200 and first.json()["skipped"] is True and "Open the app once" in first.json()["reason"]
    assert seen == []
    assert lab.get("/api/today", headers=ATHLETE).json()["brief"] is None

    assert lab.get("/api/session", headers=ATHLETE).status_code == 200
    written = lab.post("/internal/brief", headers=scheduler_token())
    assert written.status_code == 200
    assert written.json()["written"] is True and written.json()["pushed"] == 0
    # The job's reply carries the outcome only, never the note or health data.
    assert "headline" not in written.text and "no-store" in written.headers["cache-control"]
    assert seen[0]["path"] == "/brief"

    brief = lab.get("/api/today", headers=ATHLETE).json()["brief"]
    assert brief["headline"] == BRIEF["headline"] and brief["call"] == "go"
    assert set(brief) == {"date", "headline", "body", "call", "createdAt", "sleepIncluded"}


def test_brief_context_sends_no_names_or_notes(lab, monkeypatch):
    seen = []
    coach_says(monkeypatch, BRIEF, seen)
    lab.get("/api/session", headers=ATHLETE)
    assert lab.post("/internal/brief", headers=scheduler_token()).json()["written"] is True
    context = seen[0]["context"]
    section = context["brief"]
    assert {"today", "weekday", "todaySessions", "lastNightSleepReceived", "recoveryWeek", "week"} <= set(section)
    for session in section["todaySessions"] + (section["tomorrowSessions"] or []):
        assert session["status"] == "planned" or "title" not in session
    text = json.dumps(context)
    assert "Sample athlete" not in text and '"note"' not in text and '"name"' not in text
    assert len(text.encode()) <= coach.MAX_CONTEXT_BYTES


def test_done_session_titles_never_leave():
    done = digest._session({"sport": "running", "status": "done", "title": "Lunch run with a private name", "distanceMeters": 8046.72, "paceLabel": "8:30 /mi"})
    planned = digest._session({"sport": "running", "status": "planned", "title": "Easy run", "distanceMeters": 8046.72})
    assert done == {"sport": "running", "status": "done", "miles": 5.0, "paceLabel": "8:30 /mi"}
    assert planned["title"] == "Easy run"


@pytest.mark.parametrize("reply", ["not json at all", {"headline": "x", "body": "y", "call": "sprint"}, {"headline": "x", "body": "y"}])
def test_a_malformed_brief_is_not_saved(lab, monkeypatch, reply):
    coach_says(monkeypatch, reply)
    lab.get("/api/session", headers=ATHLETE)
    assert lab.post("/internal/brief", headers=scheduler_token()).status_code == 503
    assert lab.get("/api/today", headers=ATHLETE).json()["brief"] is None


def test_brief_is_skipped_when_coach_is_off(lab, monkeypatch):
    coach_says(monkeypatch, BRIEF)
    monkeypatch.setenv("COACH_ENABLED", "false")
    lab.get("/api/session", headers=ATHLETE)
    body = lab.post("/internal/brief", headers=scheduler_token()).json()
    assert body["skipped"] is True and body["reason"] == "Coach is not enabled."


def test_review_is_written_once_and_accepted_with_one_tap(lab, monkeypatch):
    seen = []
    coach_says(monkeypatch, REVIEW, seen)
    lab.get("/api/session", headers=ATHLETE)
    assert lab.get("/api/review", headers=ATHLETE).json() == {"review": None}
    written = lab.post("/internal/review", headers=scheduler_token())
    assert written.status_code == 200 and written.json()["written"] is True and written.json()["proposal"] is True
    assert seen[0]["path"] == "/review"
    review_context = seen[0]["context"]["review"]
    assert len(review_context["days"]) == 7 and len(review_context["nextWeek"]["days"]) == 7
    assert "note" not in review_context["nextWeekPreferences"] and "weekMiles" not in review_context["nextWeekPreferences"]

    again = lab.post("/internal/review", headers=scheduler_token()).json()
    assert again["skipped"] is True and len(seen) == 1

    review = lab.get("/api/review", headers=ATHLETE).json()["review"]
    assert review["grade"] == "on-track" and review["accepted"] is False and review["weekOffset"] == 1
    assert review["proposal"]["weekFeel"] == "recovery" and "preferences" not in review
    before = lab.get("/api/plan?week_offset=1", headers=ATHLETE).json()["preferences"]["weekFeel"]
    assert before != "recovery"

    assert lab.post("/api/review/accept", json={"id": "not-this-one"}, headers=ATHLETE).status_code == 409
    assert lab.post("/api/review/accept", json={"id": review["id"], "weekFeel": "hard"}, headers=ATHLETE).status_code == 422
    accepted = lab.post("/api/review/accept", json={"id": review["id"]}, headers=ATHLETE)
    assert accepted.status_code == 200
    assert accepted.json()["review"]["accepted"] is True and accepted.json()["review"]["proposal"] is None
    assert accepted.json()["plan"]["preferences"]["weekFeel"] == "recovery"
    assert lab.get("/api/plan?week_offset=1", headers=ATHLETE).json()["preferences"]["weekFeel"] == "recovery"
    # A second tap changes nothing.
    assert lab.post("/api/review/accept", json={"id": review["id"]}, headers=ATHLETE).status_code == 200


@pytest.mark.parametrize("changes", [None, {}, {"note": "private"}, {"weekMiles": {"2026-11-09": 70}}, {"mileageMiles": 500}, {"weekFeel": "sprint"}])
def test_review_keeps_the_words_and_drops_a_proposal_it_cannot_use(lab, monkeypatch, changes):
    coach_says(monkeypatch, {**REVIEW, "preferences": changes})
    lab.get("/api/session", headers=ATHLETE)
    written = lab.post("/internal/review", headers=scheduler_token()).json()
    assert written["written"] is True and written["proposal"] is False
    review = lab.get("/api/review", headers=ATHLETE).json()["review"]
    assert review["summary"] == REVIEW["summary"] and review["proposal"] is None
    assert lab.post("/api/review/accept", json={"id": review["id"]}, headers=ATHLETE).status_code == 409


def test_review_preferences_follow_the_chat_proposal_limits():
    current = {"weekFeel": "normal", "strengthSessions": 0}
    assert digest.review_preferences({"note": "x"}, current) is None
    assert digest.review_preferences({"weekMiles": {}}, current) is None
    assert digest.review_preferences({"strengthSessions": 9}, current) is None
    merged, changed = digest.review_preferences({"strengthSessions": 2}, current)
    assert merged["strengthSessions"] == 2 and merged["weekFeel"] == "normal" and changed == ["strengthSessions"]


# ── Notifications ────────────────────────────────────────────────────────────
def push_on(monkeypatch, outcome=None):
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "B" + "P" * 86)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "synthetic-private-key")
    monkeypatch.setenv("VAPID_SUBJECT", "https://synthetic-project.web.app")
    calls = []

    class WebPushException(Exception):
        def __init__(self, message, response=None):
            super().__init__(message)
            self.response = response

    def webpush(subscription_info, data, vapid_private_key, vapid_claims, ttl, timeout):
        calls.append({"endpoint": subscription_info["endpoint"], "message": json.loads(data), "claims": vapid_claims})
        if outcome:
            raise WebPushException("gone", response=types.SimpleNamespace(status_code=outcome))

    library = types.ModuleType("pywebpush")
    library.webpush, library.WebPushException = webpush, WebPushException
    monkeypatch.setitem(sys.modules, "pywebpush", library)
    return calls


def test_notifications_are_off_until_the_server_has_keys(lab):
    assert lab.get("/api/push", headers=ATHLETE).json() == {"available": False, "publicKey": None, "devices": 0}
    assert lab.post("/api/push/subscribe", json={"endpoint": APPLE, "keys": KEYS}, headers=ATHLETE).status_code == 503
    assert lab.post("/api/push/test", json={}, headers=ATHLETE).status_code == 503
    assert lab.get("/api/push").status_code == 401


def test_subscribe_accepts_only_real_push_services(lab, monkeypatch):
    push_on(monkeypatch)
    for endpoint in ("https://evil.example/collect-0123456789", "http://web.push.apple.com/plain-http-0123456789",
                     "https://web.push.apple.com.evil.example/x-0123456789", "https://user@web.push.apple.com/x-0123456789",
                     "https://169.254.169.254/computeMetadata/v1/"):
        assert lab.post("/api/push/subscribe", json={"endpoint": endpoint, "keys": KEYS}, headers=ATHLETE).status_code == 400
    ok = lab.post("/api/push/subscribe", json={"endpoint": APPLE, "keys": KEYS, "expirationTime": None}, headers=ATHLETE)
    assert ok.status_code == 200 and ok.json() == {"ok": True, "devices": 1}
    # The same phone twice is still one device.
    assert lab.post("/api/push/subscribe", json={"endpoint": APPLE, "keys": KEYS}, headers=ATHLETE).json()["devices"] == 1
    assert lab.get("/api/push", headers=ATHLETE).json()["devices"] == 1
    assert lab.post("/api/push/unsubscribe", json={"endpoint": APPLE}, headers=ATHLETE).json() == {"ok": True, "devices": 0}


def test_push_endpoints_are_real_services_only():
    assert push.valid_endpoint(APPLE)
    assert push.valid_endpoint("https://fcm.googleapis.com/fcm/send/synthetic")
    assert push.valid_endpoint("https://updates.push.services.mozilla.com/wpush/v2/synthetic")
    assert not push.valid_endpoint("https://push.apple.com.example.org/x")
    assert not push.valid_endpoint("https://localhost/x")


def test_brief_and_review_notify_the_phone(lab, monkeypatch):
    calls = push_on(monkeypatch)
    lab.get("/api/session", headers=ATHLETE)
    lab.post("/api/push/subscribe", json={"endpoint": APPLE, "keys": KEYS}, headers=ATHLETE)
    assert lab.post("/api/push/test", json={}, headers=ATHLETE).json() == {"sent": 1}
    coach_says(monkeypatch, BRIEF)
    assert lab.post("/internal/brief", headers=scheduler_token()).json()["pushed"] == 1
    coach_says(monkeypatch, REVIEW)
    assert lab.post("/internal/review", headers=scheduler_token()).json()["pushed"] == 1
    assert [call["message"]["url"] for call in calls] == ["/", "/", "/plan/"]
    assert calls[1]["message"]["title"] == BRIEF["headline"]
    assert calls[2]["message"]["title"] == "Your week in review"
    # The sender names the app's address, never a person's email.
    assert all(call["claims"] == {"sub": "https://synthetic-project.web.app"} for call in calls)


def test_a_device_that_unsubscribed_is_forgotten_and_the_brief_still_saves(lab, monkeypatch):
    push_on(monkeypatch, outcome=410)
    lab.get("/api/session", headers=ATHLETE)
    lab.post("/api/push/subscribe", json={"endpoint": APPLE, "keys": KEYS}, headers=ATHLETE)
    coach_says(monkeypatch, BRIEF)
    result = lab.post("/internal/brief", headers=scheduler_token()).json()
    assert result["written"] is True and result["pushed"] == 0
    assert lab.get("/api/push", headers=ATHLETE).json()["devices"] == 0
    assert lab.get("/api/today", headers=ATHLETE).json()["brief"]["headline"] == BRIEF["headline"]
