"""Coach reads what each run was; the athlete can overrule it; the planner believes the result."""
import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.domain import verdict
from app.domain.plan import _is_quality, _session_from_activity
from app.main import create_app
from app.services import coach
from app.store.memory import JsonStore

AS_OF = date(2026, 11, 24)


def run(run_id, day, meters, **extra):
    return {"id": run_id, "sport": "running", "date": day, "name": "Private Place Running", "distanceMeters": meters,
            "durationSeconds": meters * 0.33, "pacePerKmSeconds": 330, "avgHr": 150, "source": "garmin-personal-api", **extra}


def series(paces):
    return [{"t": 1_000_000 + index * 15_000, "pace": pace, "hr": 140 + (20 if pace < 260 else 0)} for index, pace in enumerate(paces)]


def test_only_recent_unread_runs_wait_to_be_read():
    rows = [
        run("a", "2026-11-24", 10000),
        run("b", "2026-11-23", 5000, verdict={"kind": "easy", "hard": False, "summary": "Easy."}),
        run("c", "2026-10-01", 10000),
        run("d", "2026-11-22", 300),
        {"id": "e", "sport": "cycling", "date": "2026-11-24", "distanceMeters": 30000},
        run("f", "2026-11-25", 8000),
    ]
    assert [row["id"] for row in verdict.pending(rows, AS_OF)] == ["a"]


def test_same_day_runs_ride_along_so_a_session_is_read_whole():
    rows = [run("warm", "2026-11-21", 1900, verdict={"kind": "easy", "hard": False, "summary": "Jog."}), run("rep", "2026-11-21", 1600), run("other", "2026-11-20", 8000)]
    chosen = verdict.pending(rows, AS_OF)
    together = verdict.with_same_day([row for row in chosen if row["id"] == "rep"], rows)
    assert {row["id"] for row in together} == {"rep", "warm"}


def test_trace_shows_the_shape_an_average_hides():
    text = verdict.trace_text(series([340] * 40 + [235] * 12 + [360] * 8 + [235] * 12 + [360] * 8 + [235] * 12 + [345] * 40), points=66)
    lines = text.splitlines()
    assert len(lines) <= 70
    paces = [line.split()[1] for line in lines]
    assert "6:18" in paces and "9:07" in paces  # the reps and the jog are both visible
    assert verdict.trace_text(series([340] * 4)) is None


def test_facts_sent_for_a_run_are_numbers_only():
    facts = verdict.run_facts(run("a", "2026-11-24", 10009, series=series([330] * 40), splits=[{"pacePerKmSeconds": 330}], startedAtUtc="2026-11-24T12:00:00Z"), True)
    assert facts["id"] == "a" and facts["read"] is True and facts["miles"] == 6.22
    assert facts["averagePacePerMile"] == "8:51" and "trace" in facts and facts["kilometreSplitPacesPerMile"] == "8:51"
    assert "Private Place" not in json.dumps(facts)


def test_the_planner_believes_the_verdict_over_garmins_label():
    base = run("a", "2026-11-24", 10000, trainingEffectLabel="AEROBIC_BASE")
    assert _is_quality(base) is False
    assert _is_quality({**base, "verdict": {"kind": "workout", "hard": True, "summary": "3 x 3 min"}}) is True
    labelled = run("b", "2026-11-24", 10000, trainingEffectLabel="LACTATE_THRESHOLD")
    assert _is_quality(labelled) is True
    assert _is_quality({**labelled, "verdict": {"kind": "easy", "hard": False, "summary": "Easy."}}) is False
    # Garmin's other fast-running labels count when nothing has been read yet.
    assert _is_quality(run("c", "2026-11-21", 1600, trainingEffectLabel="ANAEROBIC_CAPACITY")) is True
    assert _is_quality(run("d", "2026-11-21", 1600, trainingEffectLabel="VO2MAX")) is True


def test_a_read_run_is_named_for_what_it_was():
    session = _session_from_activity(run("a", "2026-11-24", 10000, verdict={"kind": "workout", "hard": True, "summary": "3 x 3 min at about 6:20/mi"}))
    assert session["title"] == "Workout" and session["effort"] == "hard" and session["purpose"] == "3 x 3 min at about 6:20/mi"
    unread = _session_from_activity(run("b", "2026-11-24", 10000))
    assert unread["title"] == "Private Place Running" and unread["effort"] == "unknown"


def test_the_athletes_call_wins_and_keeps_coachs_words_when_they_agree():
    read = run("a", "2026-11-24", 10000, verdict={"kind": "easy", "hard": False, "summary": "Steady 6 mi.", "reason": "Even pace.", "source": "coach"})
    hard = verdict.overruled(read, True, "now")
    assert hard == {"kind": "workout", "hard": True, "summary": "You marked this as a hard session.", "reason": "", "source": "you", "at": "now", "version": verdict.VERSION}
    same = verdict.overruled(read, False, "now")
    assert same["summary"] == "Steady 6 mi." and same["source"] == "you"
    assert verdict.overruled(run("l", "2026-11-22", 30000), False, "now")["kind"] == "long"


# --- API ---

@pytest.fixture
def store(tmp_path):
    path = tmp_path / "live.json"
    payload = {"asOf": AS_OF.isoformat(), "athlete": {}, "activities": [
        run("101", "2026-11-24", 10009, durationSeconds=1800, series=series([340] * 40 + [235] * 12 + [360] * 8 + [235] * 12 + [345] * 40), trainingEffectLabel="AEROBIC_BASE"),
        run("102", "2026-11-24", 3589),
        run("103", "2026-11-22", 24357, verdict={"kind": "long", "hard": False, "summary": "Steady 15 mi.", "source": "coach"}),
    ], "sleep": [], "wellness": [], "vo2": [], "predictions": [], "priorLoads": [], "prBuildWeeks": [], "notes": [], "sync": {}}
    path.write_text(json.dumps(payload), encoding="utf-8")
    return JsonStore(path, sample=False)


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("K_SERVICE", raising=False)
    # The fixture runs are dated, and only the last 28 days are read, so "today" is pinned.
    original = main.request_clock
    monkeypatch.setattr(main, "request_clock", lambda *args: {**original(*args), "localDate": AS_OF.isoformat()})
    with TestClient(create_app(store)) as test_client:
        yield test_client


def mock_coach(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(coach.httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **{k: v for k, v in kwargs.items() if k != "transport"}))
    monkeypatch.setattr(coach, "_service_id_token", lambda origin: "token")
    monkeypatch.setenv("COACH_ENABLED", "true")
    monkeypatch.setenv("COACH_SERVICE_URL", "https://coach-abc-uc.a.run.app")


def test_reading_saves_a_verdict_on_each_unread_run_and_nothing_else(client, store, monkeypatch):
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        answer = {"runs": [
            {"id": "101", "kind": "workout", "hard": True, "summary": "3 x 3 min at about 6:20/mi, inside 6.2 mi", "reason": "Three fast stretches."},
            {"id": "102", "kind": "easy", "hard": False, "summary": "Easy 2.2 mi", "reason": "Flat pace."},
            {"id": "103", "kind": "race", "hard": True, "summary": "Should be ignored", "reason": "Not asked."},
            {"id": "999", "kind": "easy", "hard": False, "summary": "Unknown run", "reason": ""},
        ]}
        return httpx.Response(200, json={"answer": json.dumps(answer), "model": "sonnet"})

    mock_coach(monkeypatch, handler)
    response = client.post("/api/runs/read")
    assert response.status_code == 200, response.text
    assert response.json() == {"read": 2, "remaining": 0}
    assert seen["path"] == "/runs"
    sent = seen["body"]["context"]["runs"]
    assert {row["id"]: row["read"] for row in sent} == {"101": True, "102": True}
    assert "Private Place" not in json.dumps(seen["body"])
    by_id = {row["id"]: row for row in store.snapshot().activities}
    assert by_id["101"]["verdict"]["hard"] is True and by_id["101"]["verdict"]["source"] == "coach"
    assert by_id["102"]["verdict"]["kind"] == "unknown"  # no detail: average is not evidence of easy effort
    assert by_id["103"]["verdict"]["kind"] == "long"  # an already-read run is never rewritten
    # Nothing left to read: no second call to Coach.
    seen.clear()
    assert client.post("/api/runs/read").json() == {"read": 0, "remaining": 0}
    assert seen == {}


def test_the_week_counts_the_workout_once_it_is_read(client, store):
    before = client.get("/api/plan").json()
    tuesday = next(day for day in before["days"] if day["date"] == "2026-11-24")
    assert all(session["title"] == "Private Place Running" for session in tuesday["sessions"])
    store.update_activity("101", {"verdict": {"kind": "workout", "hard": True, "summary": "3 x 3 min at about 6:20/mi", "source": "coach"}})
    after = client.get("/api/plan").json()
    tuesday = next(day for day in after["days"] if day["date"] == "2026-11-24")
    assert tuesday["sessions"][0]["title"] in {"Workout", "Private Place Running"}
    assert any(session["title"] == "Workout" and session["effort"] == "hard" for session in tuesday["sessions"])
    # The hard session is done, so no second threshold day is planned for later in the week.
    assert not any("Threshold" in session["title"] for day in after["days"] for session in day["sessions"] if session["status"] == "planned")


def test_one_tap_override_sticks_and_can_be_undone(client, store):
    marked = client.put("/api/activities/101/effort", json={"hard": True})
    assert marked.status_code == 200
    assert marked.json()["activity"]["verdict"]["source"] == "you" and marked.json()["activity"]["effort"] == "hard"
    assert verdict.pending(store.snapshot().activities, AS_OF)[0]["id"] == "102"  # a marked run is not re-read
    cleared = client.put("/api/activities/101/effort", json={"hard": None})
    assert cleared.json()["activity"]["verdict"] is None
    assert "101" in {row["id"] for row in verdict.pending(store.snapshot().activities, AS_OF)}
    assert client.put("/api/activities/nope/effort", json={"hard": True}).status_code == 404
    assert client.put("/api/activities/101/effort", json={"hard": "yes"}).status_code == 422


def test_a_sync_never_wipes_a_verdict(store):
    store.update_activity("101", {"verdict": {"kind": "workout", "hard": True, "summary": "Reps.", "source": "you"}})
    store.merge_pull({"activities": [run("101", "2026-11-24", 10010)], "end": "2026-11-24"}, {"finishedAt": "x"})
    kept = next(row for row in store.snapshot().activities if row["id"] == "101")
    assert kept["verdict"]["source"] == "you" and kept["distanceMeters"] == 10010


def test_a_bad_answer_saves_nothing(client, store, monkeypatch):
    mock_coach(monkeypatch, lambda request: httpx.Response(200, json={"answer": "They look fine!", "model": "sonnet"}))
    assert client.post("/api/runs/read").status_code == 503
    assert all("verdict" not in row or row["id"] == "103" for row in store.snapshot().activities)


def test_correction_arriving_while_coach_reads_is_preserved(client, store, monkeypatch):
    def handler(request):
        row=next(row for row in store.snapshot().activities if row['id']=='101')
        store.update_activity('101',{'verdict':verdict.overruled(row,True,'now')})
        return httpx.Response(200,json={'answer':json.dumps({'runs':[{'id':'101','kind':'easy','hard':False,'summary':'Slow average','reason':''}]}),'model':'sonnet'})
    mock_coach(monkeypatch,handler)
    assert client.post('/api/runs/read').status_code==200
    saved=next(row for row in store.snapshot().activities if row['id']=='101')['verdict']
    assert saved['source']=='you' and saved['hard'] is True
