"""Voice messages and conversational plan proposals, with synthetic data and mocked I/O."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.domain.plan_preferences import PlanPreferences
from app.services import coach, transcribe
from app.store.conversations import ConversationStore
from app.store.memory import demo_store

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 8 + b"webm" + b"\x00" * 64


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(coach, "enabled", lambda: True)
    monkeypatch.setattr(coach, "service_origin", lambda: "https://example.test")
    return create_app(demo_store(tmp_path / "data.json"))


@pytest.fixture()
def client(app):
    return TestClient(app)


def post_audio(client, data=WEBM, mime="audio/webm;codecs=opus", duration=12):
    return client.post(f"/api/coach/transcribe?duration_seconds={duration}", content=data, headers={"Content-Type": mime})


def test_voice_is_off_until_switched_on_and_never_calls_provider(client, monkeypatch):
    async def forbidden(*args):
        pytest.fail("Transcription must not run while disabled")
    monkeypatch.setattr(transcribe, "transcribe", forbidden)
    monkeypatch.delenv("TRANSCRIBE_ENABLED", raising=False)
    assert post_audio(client).status_code == 503


def test_voice_message_returns_text_and_stores_nothing(client, app, monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_ENABLED", "true")
    seen = []

    async def fake(data, mime):
        seen.append((len(data), mime))
        return "Forty miles this week with a long run Saturday."
    monkeypatch.setattr(transcribe, "transcribe", fake)
    before = app.state.store.snapshot().to_dict()
    response = post_audio(client)
    assert response.status_code == 200
    assert response.json() == {"text": "Forty miles this week with a long run Saturday."}
    assert "no-store" in response.headers["cache-control"]
    assert seen == [(len(WEBM), "audio/webm")]
    assert app.state.store.snapshot().to_dict() == before
    assert app.state.media_store is None or not app.state.media_store.list("local-development", None, None, 50).get("items")


@pytest.mark.parametrize("data,mime,duration,status", [
    (WEBM, "image/jpeg", 12, 415),
    (b"not audio at all, just bytes", "audio/webm", 12, 415),
    (WEBM, "audio/webm", 301, 400),
    (WEBM, "audio/webm", 0, 400),
])
def test_invalid_recordings_are_rejected_before_transcription(client, monkeypatch, data, mime, duration, status):
    monkeypatch.setenv("TRANSCRIBE_ENABLED", "true")

    async def forbidden(*args):
        pytest.fail("Invalid audio must not reach the provider")
    monkeypatch.setattr(transcribe, "transcribe", forbidden)
    assert post_audio(client, data, mime, duration).status_code == status


def test_silence_and_provider_failure_are_clear_retryable_errors(client, monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_ENABLED", "true")

    async def silent(*args):
        raise transcribe.NoSpeech()
    monkeypatch.setattr(transcribe, "transcribe", silent)
    assert post_audio(client).status_code == 422

    async def down(*args):
        raise transcribe.TranscriptionUnavailable()
    monkeypatch.setattr(transcribe, "transcribe", down)
    response = post_audio(client)
    assert response.status_code == 503 and "try again" in response.json()["detail"]


def test_provider_response_parsing_and_request_shape():
    body = transcribe._request_body(b"abc", "audio/mp4", "gemini-2.5-flash")
    assert body["contents"][0]["parts"][0]["inlineData"] == {"mimeType": "audio/mp4", "data": "YWJj"}
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert "thinkingConfig" not in transcribe._request_body(b"abc", "audio/mp4", "other-model")["generationConfig"]
    payload = {"candidates": [{"content": {"parts": [{"text": "Run  easy "}, {"text": "on Tuesday."}]}}]}
    assert transcribe._text(payload) == "Run easy on Tuesday."
    for empty in ("[no speech]", "No speech.", "  "):
        with pytest.raises(transcribe.NoSpeech):
            transcribe._text({"candidates": [{"content": {"parts": [{"text": empty}]}}]})
    with pytest.raises(transcribe.TranscriptionUnavailable):
        transcribe._text({"candidates": []})


@pytest.mark.parametrize("text", [
    '{"answer":"Easier week.","preferences":{"weekFeel":"recovery"}}',
    '```json\n{"answer":"Easier week.","preferences":{"weekFeel":"recovery"}}\n```',
    'Here is the plan:\n{"answer":"Easier week.","preferences":{"weekFeel":"recovery"}}\nLet me know.',
])
def test_fenced_or_wrapped_proposals_are_still_read(text):
    reply = coach.interpret_reply(text, {})
    assert reply["answer"] == "Easier week." and reply["preferences"]["weekFeel"] == "recovery"


def test_plain_text_and_clarifying_questions_stay_conversation():
    reply = coach.interpret_reply("Which day is your long run?", {})
    assert reply == {"answer": "Which day is your long run?", "preferences": None, "weekOffset": None, "rejected": False}
    reply = coach.interpret_reply('{"answer":"Which day is your long run?","preferences":null,"weekOffset":1}', {})
    assert reply["preferences"] is None and reply["weekOffset"] == 1 and not reply["rejected"]
    assert coach.interpret_reply('{"answer":"Hm","preferences":{"mileageMiles":500}}', {})["rejected"] is True


def test_spoken_week_gets_a_plan_without_any_checkbox(client, app, monkeypatch):
    seen = []
    spoken = "So this week I want about forty miles, long run Saturday, and I'm not running Wednesday because I travel. " * 24

    async def ask(question, context, origin):
        seen.append((question, context))
        return {"answer": json.dumps({"answer": "Here is a forty-mile week around your travel.", "weekOffset": 1,
                                     "preferences": {"mileageMiles": 40, "availableDays": ["Monday", "Tuesday", "Thursday", "Saturday", "Sunday"], "fullRestDays": ["Wednesday"]}}), "model": "sonnet"}
    monkeypatch.setattr(coach, "ask", ask)
    assert 2000 < len(spoken.strip()) <= coach.MAX_QUESTION_CHARS
    response = client.post("/api/coach", json={"question": spoken, "sessionVersion": 0, "requestId": "12345678-1234-1234-1234-123456789012"})
    assert response.status_code == 200
    body = response.json()
    question, context = seen[0]
    assert question == spoken.strip()
    assert context["planProposalAllowed"] is True and "planProposalRequested" not in context
    assert "requestedWeekOffset" not in context
    assert body["preferences"]["fullRestDays"] == ["Wednesday"]
    assert body["proposal"]["basis"]["weekOffset"] == 1
    assert body["session"]["weekOffset"] == 1
    assert app.state.store.snapshot().plan_preferences.get("mileageMiles") != 40


def test_follow_up_question_keeps_the_open_proposal(client, monkeypatch):
    answers = iter([
        json.dumps({"answer": "Draft week.", "preferences": {"weekFeel": "recovery"}}),
        "Recovery because your sleep dipped.",
    ])

    async def ask(question, context, origin):
        return {"answer": next(answers), "model": "sonnet"}
    monkeypatch.setattr(coach, "ask", ask)
    first = client.post("/api/coach", json={"question": "Easier week please", "sessionVersion": 0}).json()
    second = client.post("/api/coach", json={"question": "Why?", "sessionVersion": first["session"]["version"]}).json()
    assert second["answer"] == "Recovery because your sleep dipped."
    assert second["proposal"]["weekStart"] == first["proposal"]["weekStart"]
    assert second["preferences"]["weekFeel"] == "recovery"


def seeded(app, week_start, accepted=False, week_offset=0):
    store = ConversationStore(app.state.profiles)
    preferences = PlanPreferences(mileageMiles=30).model_dump()
    store.save("local-development", 0, {"turns": [], "weekOffset": week_offset, "accepted": accepted,
                                        "reply": {"answer": "Draft", "model": "sonnet", "preferences": preferences,
                                                  "proposal": {"weekStart": week_start.isoformat(), "requestConflict": False}}})
    return store


def monday(app):
    today = date.fromisoformat(app.state.store.snapshot().as_of)
    return today - timedelta(days=today.weekday())


def load(client):
    return client.post("/api/coach", json={"question": "load", "action": "load"}).json()["session"]


def test_next_week_proposal_becomes_this_week_after_monday(client, app):
    # Saved on Sunday for "next week": seen from inside that week it is offset 0.
    seeded(app, monday(app), week_offset=1)
    session = load(client)
    assert session["weekOffset"] == 0
    assert session["reply"]["proposal"]["weekStart"] == monday(app).isoformat()
    assert session["reply"]["proposal"]["days"]
    assert session["version"] == 2
    body = {**session["reply"]["preferences"], "conversationVersion": session["version"], "weekOffset": 0}
    assert client.post("/api/plan", json=body).status_code == 200


def test_unaccepted_proposal_from_a_past_week_carries_into_this_week(client, app):
    seeded(app, monday(app) - timedelta(days=7))
    proposal = load(client)["reply"]["proposal"]
    assert proposal["weekStart"] == monday(app).isoformat() and proposal["carriedOver"] is True


def test_accepted_proposal_from_a_past_week_is_cleared(client, app):
    seeded(app, monday(app) - timedelta(days=7), accepted=True)
    session = load(client)
    assert "proposal" not in session["reply"] and "preferences" not in session["reply"]
    assert session["reply"]["answer"] == "Draft"
    assert load(client)["version"] == session["version"]


def test_schedule_editor_save_keeps_coach_dated_runs(client, app):
    start = monday(app)
    upcoming, old = (start + timedelta(days=5)).isoformat(), (start - timedelta(days=3)).isoformat()
    saved = PlanPreferences(mileageMiles=40, availableDays=["Tuesday", "Saturday"], datedRunMiles={upcoming: 13.1, old: 8}).model_dump()
    app.state.store.update_plan_preferences(saved)
    editor = {key: value for key, value in saved.items() if key != "datedRunMiles"}
    assert client.post("/api/plan", json={**editor, "weekFeel": "recovery"}).status_code == 200
    stored = app.state.store.snapshot().plan_preferences
    assert stored["weekFeel"] == "recovery"
    assert stored["datedRunMiles"] == {upcoming: 13.1}
    assert client.post("/api/plan", json={**editor, "datedRunMiles": {}}).status_code == 200
    assert app.state.store.snapshot().plan_preferences["datedRunMiles"] == {}
