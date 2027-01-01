"""Security boundaries using synthetic tokens, data and mocked services only."""

import base64
import json
import logging
import os
import stat
import sys
import time
import types

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.garmin.client import TOKEN_URL, BearerToken, GarminFailureStage, GarminPersonalApiError, PersonalApiClient
from app.services import secrets
from app.store.memory import demo_store, file_live_store


@pytest.fixture()
def secured(tmp_path, monkeypatch):
    for name in ("K_SERVICE", "CLOUD_RUN_JOB", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT", "FIREBASE_AUTH_EMULATOR_HOST", "GARMIN_PERSONAL_API_KEY", "AUTH_PROXY", "SECRET_SOURCE", "STORE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    return TestClient(main.create_app(demo_store(tmp_path / "overlay.json")))


def firebase(monkeypatch, *, email="athlete@example.com", verified=True, provider="google.com", reject=False):
    calls = []

    def verify(token, *, check_revoked):
        calls.append(token)
        assert check_revoked is True
        if reject:
            raise ValueError("Authorization Bearer synthetic-private-token health-marker")
        return {"uid": "synthetic-athlete", "email": email, "email_verified": verified, "firebase": {"sign_in_provider": provider}}

    admin = types.ModuleType("firebase_admin")
    admin._apps = [object()]
    admin.auth = types.SimpleNamespace(verify_id_token=verify)
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", admin.auth)
    return calls


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/session"), ("GET", "/api/meta"), ("GET", "/api/today"), ("GET", "/api/activities"),
    ("GET", "/api/activities/synthetic-private-id"), ("GET", "/api/load"),
    ("GET", "/api/fitness"), ("GET", "/api/recovery"), ("GET", "/api/plan"),
    ("POST", "/api/plan"), ("GET", "/api/settings"), ("PUT", "/api/settings"),
    ("GET", "/api/notes"), ("POST", "/api/notes"), ("PATCH", "/api/notes/synthetic-private-id"),
    ("POST", "/api/sync"), ("GET", "/api/health/today"), ("GET", "/api/new-route"),
])
def test_every_data_route_rejects_before_validation(secured, method, path):
    response = secured.request(method, path, content="malformed sensitive-health-input", headers={"Content-Type": "application/json"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Sign in required."}
    assert "no-store" in response.headers["cache-control"]


def test_without_sign_in_only_the_same_computer_gets_in(tmp_path, monkeypatch):
    """A web page can point its own name at 127.0.0.1. Its name still gives it away."""
    for name in ("K_SERVICE", "CLOUD_RUN_JOB", "AUTH_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    client = TestClient(main.create_app(demo_store(tmp_path / "overlay.json")))
    for host in ("127.0.0.1:8080", "localhost:8080", "[::1]:8080"):
        assert client.get("/api/today", headers={"Host": host}).status_code == 200
    for host in ("rebind.example.com:8080", "192.168.1.20:8080", "127.0.0.1.example.com", "127.0.0.1.:8080"):
        refused = client.get("/api/today", headers={"Host": host})
        assert refused.status_code == 403 and set(refused.json()) == {"detail"}
    # Another website's page can post without asking first, as long as it doesn't say it sends JSON.
    asked = lambda page: client.post("/api/coach", content='{"question": "Hi"}', headers={"Host": "127.0.0.1:8080", "Origin": page, "Content-Type": "text/plain"}).status_code
    assert asked("https://example.com") == asked("null") == asked("http://127.0.0.1:4000") == 403 and asked("http://127.0.0.1:3000") == 503


def test_public_liveness_is_constant_and_does_not_read_store(secured, monkeypatch):
    def forbidden():
        pytest.fail("Liveness must not read health data or secret configuration")

    monkeypatch.setattr(secured.app.state.store, "snapshot", forbidden)
    monkeypatch.setattr(main, "secret_status", forbidden)
    response = secured.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("path", ["/api/meta", "/api/today", "/api/notes", "/api/activities/missing"])
def test_authenticated_responses_and_errors_are_not_cacheable(secured, monkeypatch, path):
    firebase(monkeypatch)
    response = secured.get(path, headers={"Authorization": "Bearer synthetic-token"})
    assert response.status_code in {200, 404}
    assert response.headers["cache-control"] == "no-store, private"
    assert response.headers["pragma"] == "no-cache"
    assert "Authorization" in response.headers["vary"]


@pytest.mark.parametrize("verified,provider,email", [
    (False, "google.com", "athlete@example.com"), ("true", "google.com", "athlete@example.com"),
    (True, "password", "athlete@example.com"), (True, "custom", "athlete@example.com"),
    (True, None, "athlete@example.com"), (True, "google.com", "other@example.com"),
])
def test_only_verified_allowlisted_google_signins_work(secured, monkeypatch, verified, provider, email):
    firebase(monkeypatch, verified=verified, provider=provider, email=email)
    assert secured.get("/api/meta", headers={"Authorization": "Bearer synthetic-token"}).status_code == 403


def test_direct_mode_ignores_spoofed_gateway_headers(secured, monkeypatch):
    calls = firebase(monkeypatch)
    forwarded = {"X-Forwarded-Authorization": "Bearer forwarded-token", "X-Apigateway-Api-Userinfo": "untrusted-claims"}
    assert secured.get("/api/meta", headers=forwarded).status_code == 401
    assert not calls
    assert secured.get("/api/meta", headers={**forwarded, "Authorization": "Bearer direct-token"}).status_code == 200
    assert calls == ["direct-token"]


def test_gateway_mode_requires_and_verifies_original_firebase_token(secured, monkeypatch):
    monkeypatch.setenv("AUTH_PROXY", "gcp-api-gateway")
    calls = firebase(monkeypatch)
    assert secured.get("/api/meta", headers={"Authorization": "Bearer service-identity"}).status_code == 401
    assert not calls
    response = secured.get("/api/meta", headers={"Authorization": "Bearer service-identity", "X-Forwarded-Authorization": "Bearer firebase-user"})
    assert response.status_code == 200
    assert "X-Forwarded-Authorization" in response.headers["vary"]
    assert calls == ["firebase-user"]
    firebase(monkeypatch, reject=True)
    assert secured.get("/api/meta", headers={"X-Forwarded-Authorization": "Bearer invalid"}).status_code == 401


@pytest.mark.parametrize("origin,allowed", [("http://localhost:3000", True), ("https://evil.invalid", False)])
@pytest.mark.parametrize("signed_in", [False, True])
def test_cors_wraps_auth_failures_for_allowed_origins(secured, monkeypatch, origin, allowed, signed_in):
    firebase(monkeypatch, email="other@example.com")
    headers = {"Origin": origin}
    if signed_in:
        headers["Authorization"] = "Bearer synthetic-token"
    response = secured.get("/api/meta", headers=headers)
    assert response.status_code == (403 if signed_in else 401)
    assert response.headers.get("access-control-allow-origin") == (origin if allowed else None)
    assert "no-store" in response.headers["cache-control"]


def test_invalid_proxy_fails_closed_even_with_local_auth_disabled(secured, monkeypatch):
    monkeypatch.setenv("AUTH_PROXY", "typo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    assert secured.get("/api/meta").status_code == 503


@pytest.mark.parametrize("setting", [None, "false", "typo"])
def test_cloud_run_cannot_disable_authentication(secured, monkeypatch, setting):
    monkeypatch.setenv("K_SERVICE", "synthetic-service")
    if setting is None:
        monkeypatch.delenv("AUTH_REQUIRED")
    else:
        monkeypatch.setenv("AUTH_REQUIRED", setting)
    assert secured.get("/api/meta").status_code == 401


def test_missing_allowlist_and_cloud_auth_emulator_fail_closed(secured, monkeypatch):
    monkeypatch.delenv("ALLOWED_EMAIL")
    assert secured.get("/api/meta").status_code == 503
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    monkeypatch.setenv("K_SERVICE", "synthetic-service")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    assert secured.get("/api/meta", headers={"Authorization": "Bearer synthetic-token"}).status_code == 503


def test_live_local_mode_defaults_to_authentication(secured, monkeypatch):
    monkeypatch.setenv("DATA_MODE", "live")
    monkeypatch.delenv("AUTH_REQUIRED")
    assert secured.get("/api/meta").status_code == 401


@pytest.mark.parametrize("project,store", [(None, "firestore"), ("synthetic-project", "file"), ("synthetic-project", "typo")])
def test_cloud_live_store_never_falls_back_to_local_files(secured, monkeypatch, project, store):
    monkeypatch.setenv("K_SERVICE", "synthetic-service")
    monkeypatch.setenv("DATA_MODE", "live")
    monkeypatch.setenv("STORE", store)
    if project:
        monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project)
    with pytest.raises(RuntimeError, match="requires a project and Firestore"):
        main.build_store()


def test_cloud_live_store_uses_firestore_with_project(secured, monkeypatch):
    monkeypatch.setenv("K_SERVICE", "synthetic-service")
    monkeypatch.setenv("DATA_MODE", "live")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "synthetic-project")
    marker = object()

    def firestore(project):
        assert project == "synthetic-project"
        return marker

    monkeypatch.setattr(main, "FirestoreStore", firestore)
    assert main.build_store() is marker


@pytest.mark.parametrize("source,project,cloud", [("gcp", None, False), ("gcp", "synthetic-project", False), ("auto", "synthetic-project", False), ("env", "synthetic-project", True), ("auto", "synthetic-project", True), ("typo", None, False)])
def test_secret_manager_never_falls_back_to_environment(secured, monkeypatch, source, project, cloud):
    monkeypatch.setenv("SECRET_SOURCE", source)
    monkeypatch.setenv("GARMIN_PERSONAL_API_KEY", "synthetic-env-key")
    if project:
        monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", project)
    if cloud:
        monkeypatch.setenv("K_SERVICE", "synthetic-service")
    monkeypatch.setattr(secrets, "_secret_exists", lambda *args: (False, "not available"))
    monkeypatch.setattr(secrets, "_access_secret", lambda *args: "")
    assert secrets.secret_status()["secretConfigured"] is False
    with pytest.raises(RuntimeError):
        secrets.load_garmin_api_key()


def test_explicit_local_env_secret_still_works(secured, monkeypatch):
    monkeypatch.setenv("SECRET_SOURCE", "env")
    monkeypatch.setenv("GARMIN_PERSONAL_API_KEY", "synthetic-local-key")
    assert secrets.load_garmin_api_key() == "synthetic-local-key"
    assert secrets.secret_status() == {"secretConfigured": True, "secretSource": "env"}


def test_cloud_loads_secret_manager_payload_only(secured, monkeypatch):
    monkeypatch.setenv("K_SERVICE", "synthetic-service")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "synthetic-project")
    monkeypatch.setenv("GARMIN_PERSONAL_API_KEY", "synthetic-env-key")
    monkeypatch.setattr(secrets, "_secret_exists", lambda *args: (True, ""))

    def access(project, name):
        assert project == "synthetic-project"
        assert name == "GARMIN_PERSONAL_API_KEY"
        return "synthetic-manager-key"

    monkeypatch.setattr(secrets, "_access_secret", access)
    assert secrets.secret_status() == {"secretConfigured": True, "secretSource": "secret-manager"}
    assert secrets.load_garmin_api_key() == "synthetic-manager-key"


def test_secret_status_needs_only_version_access_permission(secured, monkeypatch):
    from google.cloud import secretmanager

    monkeypatch.setenv("SECRET_SOURCE", "gcp")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "synthetic-project")
    calls = []

    class AccessorOnlyClient:
        def get_secret(self, **kwargs):
            pytest.fail("secretAccessor does not grant secrets.get")

        def access_secret_version(self, *, request):
            calls.append(request["name"])
            return types.SimpleNamespace(payload=types.SimpleNamespace(data=b"synthetic-secret"))

    monkeypatch.setattr(secretmanager, "SecretManagerServiceClient", AccessorOnlyClient)
    assert secrets.secret_status() == {"secretConfigured": True, "secretSource": "secret-manager"}
    assert calls == ["projects/synthetic-project/secrets/GARMIN_PERSONAL_API_KEY/versions/latest"]


def test_upstream_error_body_and_bearer_never_escape(secured, caplog):
    private = "synthetic-bearer-value"
    health = "synthetic-health-record"

    def handler(request):
        assert request.headers["Authorization"] == f"Bearer {private}"
        return httpx.Response(500, text=f"Authorization: Bearer {private} {health}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        api = PersonalApiClient(http)
        api.use_token(BearerToken(private, time.time() + 86400))
        with pytest.raises(GarminPersonalApiError) as caught:
            api.get("/activity-service/activity/private-id")
    assert caught.value.status_code == 500
    assert private not in str(caught.value)
    assert health not in str(caught.value)
    assert "private-id" not in str(caught.value)
    assert private not in caplog.text
    assert health not in caplog.text


@pytest.mark.parametrize("url", ["https://attacker.invalid/collect", "//attacker.invalid/collect", "http://attacker.invalid/collect"])
def test_garmin_bearer_cannot_be_sent_to_other_hosts(secured, url):
    def forbidden(request):
        pytest.fail("Rejected URLs must not make a network request")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as http:
        api = PersonalApiClient(http)
        api.use_token(BearerToken("synthetic-private-token", time.time() + 86400))
        with pytest.raises(GarminPersonalApiError, match="relative API path"):
            api.get(url)


def test_auth_exception_does_not_expose_token_or_health_record(secured, monkeypatch, caplog):
    firebase(monkeypatch, reject=True)
    with caplog.at_level(logging.INFO):
        response = secured.get("/api/meta", headers={"Authorization": "Bearer synthetic-private-token"})
    assert response.status_code == 401
    for private in ("synthetic-private-token", "health-marker", "Authorization Bearer"):
        assert private not in response.text + caplog.text


@pytest.mark.parametrize("failure", ["credential", "garmin", "storage"])
def test_sync_failure_messages_and_logs_are_sanitized(secured, tmp_path, monkeypatch, caplog, failure):
    firebase(monkeypatch)
    secured.app.state.store = file_live_store(tmp_path / "live.json")
    marker = "Authorization: Bearer synthetic-private-token health-marker"
    monkeypatch.setattr(main, "secret_status", lambda: {"secretConfigured": True})

    def fail():
        raise RuntimeError(marker)

    if failure == "credential":
        monkeypatch.setattr(main, "load_garmin_api_key", fail)
    else:
        monkeypatch.setattr(main, "load_garmin_api_key", lambda: "synthetic-key")
        if failure == "storage":
            monkeypatch.setattr(secured.app.state.store, "read_token", fail)
        else:
            def garmin_fail(self, key):
                raise GarminPersonalApiError(marker, status_code=500)

            monkeypatch.setattr(PersonalApiClient, "obtain_token", garmin_fail)
    with caplog.at_level(logging.INFO):
        response = secured.post("/api/sync", headers={"Authorization": "Bearer firebase-user"})
    assert response.status_code == (502 if failure == "garmin" else 503)
    assert "no-store" in response.headers["cache-control"]
    for private in ("synthetic-private-token", "health-marker", "Authorization: Bearer"):
        assert private not in response.text + caplog.text


def test_local_token_and_health_files_are_private_atomic_writes(secured, tmp_path):
    store = file_live_store(tmp_path / "live.json")
    store.save_token("synthetic-private-token", 2000000000, "synthetic-fingerprint")
    store.update_athlete({"currentAge": 35})
    assert store.read_token()["accessToken"] == "synthetic-private-token"
    assert store.snapshot().athlete["currentAge"] == 35
    assert not list(tmp_path.glob(".private-*.json"))
    if os.name != "nt":
        for path in (tmp_path / "token.json", tmp_path / "live.json"):
            assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("stage,status", [
    (GarminFailureStage.TOKEN_EXCHANGE, 401), (GarminFailureStage.TOKEN_EXCHANGE, 403),
    (GarminFailureStage.DATA_READ, 401), (GarminFailureStage.DATA_READ, 403),
    (GarminFailureStage.DATA_READ, 500),
])
def test_sync_diagnoses_key_rejection_only_at_token_exchange(secured, tmp_path, monkeypatch, caplog, stage, status):
    firebase(monkeypatch)
    secured.app.state.store = file_live_store(tmp_path / "live.json")
    secret = "synthetic-private-key-marker"
    payload = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 86400}).encode()).rstrip(b"=").decode()
    token = f"e30.{payload}.synthetic-private-token-marker"
    health = "synthetic-private-health-marker"
    monkeypatch.setattr(main, "secret_status", lambda: {"secretConfigured": True})
    monkeypatch.setattr(main, "load_garmin_api_key", lambda: secret)

    def handler(request):
        if str(request.url) == TOKEN_URL:
            assert request.method == "POST"
            assert request.content == b""
            assert request.headers["Authorization"] == f"ApiKey {secret}"
            if stage is GarminFailureStage.DATA_READ:
                return httpx.Response(200, text=token)
        return httpx.Response(status, text=f"Authorization Bearer {secret} {token} {health}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        monkeypatch.setattr(main, "PersonalApiClient", lambda: PersonalApiClient(http))
        with caplog.at_level(logging.INFO):
            response = secured.post("/api/sync", headers={"Authorization": "Bearer firebase-user"})
    interrupted = stage is GarminFailureStage.DATA_READ and status == 500
    assert response.status_code == (200 if interrupted else 502)
    if stage is GarminFailureStage.TOKEN_EXCHANGE:
        assert "rejected the configured Personal API key" in response.json()["detail"]
        assert "has not expired" in response.json()["detail"]
    elif status in {401, 403}:
        assert "rejected access to its data after authentication" in response.json()["detail"]
        assert "copied correctly" not in response.text
    else:
        assert response.json()["partial"] is True
        assert response.json()["warnings"] == ["upstream_unavailable"]
    if not interrupted:
        assert f"stage {stage.value}, upstream status {status}" in caplog.text
    assert "no-store" in response.headers["cache-control"]
    for private in (secret, token, health, "Authorization Bearer", "/activitylist-service/"):
        assert private not in response.text + caplog.text


def test_sync_diagnostic_logs_accept_only_validated_stage_and_http_status(secured, tmp_path, monkeypatch, caplog):
    firebase(monkeypatch)
    secured.app.state.store = file_live_store(tmp_path / "live.json")
    marker = "synthetic-private-marker"
    monkeypatch.setattr(main, "secret_status", lambda: {"secretConfigured": True})
    monkeypatch.setattr(main, "load_garmin_api_key", lambda: "synthetic-key")

    def fail(self, key):
        raise GarminPersonalApiError(marker, status_code=marker, path=marker, stage=marker)

    monkeypatch.setattr(PersonalApiClient, "obtain_token", fail)
    with caplog.at_level(logging.INFO):
        response = secured.post("/api/sync", headers={"Authorization": "Bearer firebase-user"})
    assert response.status_code == 502
    assert response.json()["detail"] == "Garmin sync failed. Try again later."
    assert "stage unknown, upstream status None" in caplog.text
    assert marker not in response.text + caplog.text


def test_session_checks_authorization_without_reading_health_store(secured, monkeypatch):
    def forbidden():
        pytest.fail("Session check must not read health records")

    monkeypatch.setattr(secured.app.state.store, "snapshot", forbidden)
    calls = firebase(monkeypatch)
    response = secured.get("/api/session", headers={"Authorization": "Bearer synthetic-token"})
    assert response.status_code == 200
    assert response.json() == {"authorized": True}
    assert calls == ["synthetic-token"]
    assert response.headers["cache-control"] == "no-store, private"
    firebase(monkeypatch, email="other@example.com")
    assert secured.get("/api/session", headers={"Authorization": "Bearer synthetic-token"}).status_code == 403
    firebase(monkeypatch, reject=True)
    assert secured.get("/api/session", headers={"Authorization": "Bearer synthetic-token"}).status_code == 401


# ── Nightly scheduled sync: /internal/sync ──────────────────────────────────
SCHEDULER = "training-lab-scheduler@synthetic-project.iam.gserviceaccount.com"


def google_token(email, verified=True):
    part = lambda data: base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()
    return f"{part({'alg': 'RS256'})}.{part({'email': email, 'email_verified': verified})}.SIGNATURE_REMOVED_BY_GOOGLE"


def test_scheduled_sync_is_off_unless_configured_and_deployed(secured, monkeypatch):
    headers = {"Authorization": f"Bearer {google_token(SCHEDULER)}"}
    assert secured.post("/internal/sync", headers=headers).status_code == 404
    monkeypatch.setenv("SCHEDULER_INVOKER", SCHEDULER)
    assert secured.post("/internal/sync", headers=headers).status_code == 404  # not on Cloud Run
    monkeypatch.delenv("SCHEDULER_INVOKER")
    monkeypatch.setenv("K_SERVICE", "training-lab-api")
    assert secured.post("/internal/sync", headers=headers).status_code == 404


def test_scheduled_sync_admits_only_the_scheduler(secured, monkeypatch):
    monkeypatch.setenv("SCHEDULER_INVOKER", SCHEDULER)
    monkeypatch.setenv("K_SERVICE", "training-lab-api")
    assert secured.post("/internal/sync").status_code == 401
    assert secured.post("/internal/sync", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    assert secured.post("/internal/sync", headers={"Authorization": "Bearer a.%%%.c"}).status_code == 401
    assert secured.get("/internal/sync", headers={"Authorization": f"Bearer {google_token(SCHEDULER)}"}).status_code == 405
    for email, verified in [("training-lab-gateway@synthetic-project.iam.gserviceaccount.com", True), ("athlete@example.com", True), (SCHEDULER, False)]:
        response = secured.post("/internal/sync", headers={"Authorization": f"Bearer {google_token(email, verified)}"})
        assert response.status_code == 403
    # The gateway forwards the athlete's token in a second header. That is not a way in.
    firebase(monkeypatch)
    gateway = {"Authorization": f"Bearer {google_token('training-lab-gateway@synthetic-project.iam.gserviceaccount.com')}", "X-Forwarded-Authorization": "Bearer firebase-user"}
    assert secured.post("/internal/sync", headers=gateway).status_code == 403
    allowed = secured.post("/internal/sync", headers={"Authorization": f"Bearer {google_token(SCHEDULER.upper())}"})
    assert allowed.status_code == 200
    assert allowed.json() == {"sample": True, "live": False}
    assert "no-store" in allowed.headers["cache-control"]


def test_scheduler_token_does_not_open_the_athlete_api(secured, monkeypatch):
    monkeypatch.setenv("SCHEDULER_INVOKER", SCHEDULER)
    monkeypatch.setenv("K_SERVICE", "training-lab-api")
    firebase(monkeypatch, reject=True)
    headers = {"Authorization": f"Bearer {google_token(SCHEDULER)}"}
    for method, path in [("POST", "/api/sync"), ("GET", "/api/today"), ("GET", "/api/meta")]:
        assert secured.request(method, path, headers=headers).status_code == 401
