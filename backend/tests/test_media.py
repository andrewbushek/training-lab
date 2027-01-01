"""Synthetic media only. No Google calls, real photos, microphones or credentials."""
import io
import json
import sys
import threading
import types
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.services import media
from app.store.memory import demo_store

AUDIO = b'\x1a\x45\xdf\xa3webm' + b'\x00' * 32


def ident():
    return uuid4().hex


def photo(format="PNG", size=(24, 18)):
    output = io.BytesIO()
    Image.new("RGB", size, "red").save(output, format=format)
    return output.getvalue()


@pytest.fixture()
def store():
    return media.PrivateMediaStore(media.MemoryObjects())


@pytest.fixture()
def client(tmp_path, monkeypatch, store):
    for name in ("K_SERVICE", "CLOUD_RUN_JOB", "GOOGLE_CLOUD_PROJECT", "GCP_PROJECT", "AUTH_PROXY", "MEDIA_BUCKET", "FIREBASE_AUTH_EMULATOR_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("ALLOWED_EMAIL", "athlete@example.com")
    admin = types.ModuleType("firebase_admin")
    admin._apps = [object()]
    def verify(token, **kwargs):
        if token == "bad":
            raise ValueError("private-token")
        return {"email": "athlete@example.com", "email_verified": True, "uid": token, "firebase": {"sign_in_provider": "google.com"}}
    admin.auth = types.SimpleNamespace(verify_id_token=verify)
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", admin.auth)
    return TestClient(main.create_app(demo_store(tmp_path / "overlay.json"), media_store=store))


def upload(client, id=None, data=AUDIO, mime="audio/webm", owner="athlete", context="thought", duration="1"):
    return client.put(f"/api/media/{id or ident()}?context={context}&duration_seconds={duration}", content=data,
                      headers={"Authorization": f"Bearer {owner}", "Content-Type": mime})


@pytest.mark.parametrize("method,path", [("GET", "/api/media"), ("PUT", "/api/media/invalid"), ("GET", "/api/media/invalid/content"), ("DELETE", "/api/media/invalid")])
def test_auth_precedes_body_and_path_validation(client, method, path):
    result = client.request(method, path, content=b"private-data")
    assert result.status_code == 401
    assert "no-store" in result.headers["cache-control"]
    assert "private-data" not in result.text


def test_upload_list_play_delete(client):
    id = ident()
    result = upload(client, id)
    assert result.status_code == 200, result.text
    item = result.json()
    assert item["status"] == "ready"
    assert item["bytes"] == len(AUDIO)
    assert "sha256" not in item
    headers = {"Authorization": "Bearer athlete"}
    listed = client.get("/api/media", headers=headers)
    assert listed.json()["items"] == [item]
    assert listed.json()["usage"] == {"bytes": len(AUDIO), "count": 1}
    played = client.get(f"/api/media/{id}/content", headers=headers)
    assert played.content == AUDIO
    assert played.headers["content-type"] == "audio/webm"
    assert played.headers["cache-control"] == "no-store, private"
    assert played.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in played.headers["content-disposition"]
    assert client.delete(f"/api/media/{id}", headers=headers).status_code == 200
    assert client.delete(f"/api/media/{id}", headers=headers).status_code == 200
    assert client.get(f"/api/media/{id}/content", headers=headers).status_code == 404
    assert client.get("/api/media", headers=headers).json()["usage"] == {"bytes": 0, "count": 0}


def test_idempotent_retries_and_different_upload_conflict(client):
    id = ident()
    first = upload(client, id).json()
    assert upload(client, id).json() == first
    assert upload(client, id, data=AUDIO + b"different").status_code == 409
    assert upload(client, id, context="note").status_code == 409
    assert upload(client, id, duration="2").status_code == 409
    listed = client.get("/api/media", headers={"Authorization": "Bearer athlete"}).json()
    assert listed["usage"]["count"] == 1


def test_user_isolation_and_non_user_controlled_prefix(client, store):
    id = ident()
    assert upload(client, id, owner="one").status_code == 200
    assert client.get(f"/api/media/{id}/content", headers={"Authorization": "Bearer two"}).status_code == 404
    assert client.get("/api/media", headers={"Authorization": "Bearer two"}).json()["items"] == []
    assert client.delete(f"/api/media/{id}", headers={"Authorization": "Bearer two"}).status_code == 200
    assert store.get("one", id)[1] == AUDIO
    assert store.prefix("../../private") != "../../private"


@pytest.mark.parametrize("mime,data,status", [("text/html", b"<script>alert(1)</script>", 415), ("image/svg+xml", b"<svg/>", 415), ("audio/webm", b"<script/>" * 20, 415), ("image/png", b"not-image", 415), ("image/jpeg", photo(), 415), ("audio/webm", b"", 413)])
def test_rejects_unsupported_or_mismatched_containers(client, mime, data, status):
    assert upload(client, data=data, mime=mime).status_code == status


@pytest.mark.parametrize("duration", ["0", "-1", "301", "nan", "inf"])
def test_audio_duration_metadata_bounds(client, duration):
    assert upload(client, duration=duration).status_code == 400


def test_header_and_stream_size_limits(client, monkeypatch):
    monkeypatch.setattr(media, "MAX_AUDIO_BYTES", 32)
    assert upload(client).status_code == 413
    result = client.put(f"/api/media/{ident()}?duration_seconds=1", content=iter([AUDIO[:20], AUDIO[20:]]), headers={"Authorization": "Bearer athlete", "Content-Type": "audio/webm"})
    assert result.status_code == 413


def test_photo_normalizes_and_strips_exif(client):
    original = Image.new("RGB", (40, 30), "blue")
    exif = Image.Exif()
    exif[270] = "private-photo-description"
    exif[274] = 6
    output = io.BytesIO()
    original.save(output, format="JPEG", exif=exif)
    result = upload(client, data=output.getvalue(), mime="image/jpeg")
    assert result.status_code == 200
    assert result.json()["kind"] == "photo"
    response = client.get(f'/api/media/{result.json()["id"]}/content', headers={"Authorization": "Bearer athlete"})
    with Image.open(io.BytesIO(response.content)) as clean:
        assert clean.format == "JPEG"
        assert clean.size == (30, 40)
        assert not clean.getexif()
        assert "private-photo-description".encode() not in response.content


def test_oversized_pixel_images_and_animation_fail(client, monkeypatch):
    monkeypatch.setattr(media, "MAX_PIXELS", 100)
    assert upload(client, data=photo(), mime="image/png").status_code == 413
    monkeypatch.setattr(media, "MAX_PIXELS", 20_000_000)
    frames = [Image.new("RGB", (10,10), c) for c in ("red", "blue")]
    output = io.BytesIO()
    frames[0].save(output, format="WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0)
    assert upload(client, data=output.getvalue(), mime="image/webp").status_code == 415


def test_quota_and_daily_limits(store, monkeypatch):
    monkeypatch.setattr(media, "MAX_TOTAL_BYTES", len(AUDIO))
    first = ident()
    store.upload("one", first, AUDIO, "audio/webm", "thought", 1)
    with pytest.raises(media.MediaError) as e:
        store.upload("one", ident(), AUDIO, "audio/webm", "thought", 1)
    assert e.value.status == 413
    store.delete("one", first)
    monkeypatch.setattr(media, "MAX_DAILY_UPLOADS", 1)
    with pytest.raises(media.MediaError) as e:
        store.upload("one", ident(), AUDIO, "audio/webm", "thought", 1)
    assert e.value.status == 429


def test_concurrent_reservations_do_not_exceed_quota(store, monkeypatch):
    monkeypatch.setattr(media, "MAX_ITEMS", 3)
    def save(_):
        try:
            store.upload("one", ident(), AUDIO, "audio/webm", "thought", 1)
            return True
        except media.MediaError:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(save, range(16)))
    assert sum(results) == 3
    assert store.list("one")["usage"] == {"bytes": len(AUDIO)*3, "count": 3}


def test_uncertain_upload_is_visible_and_retryable(store, monkeypatch):
    original = store.objects.write
    id = ident()
    def fail_after_write(key, *args):
        original(key, *args)
        if key.endswith(id):
            raise RuntimeError("uncertain-write")
    monkeypatch.setattr(store.objects, "write", fail_after_write)
    with pytest.raises(RuntimeError):
        store.upload("one", id, AUDIO, "audio/webm", "thought", 1)
    assert store.list("one")["items"][0]["status"] == "pending"
    assert store.list("one")["usage"]["bytes"] == len(AUDIO)
    monkeypatch.setattr(store.objects, "write", original)
    assert store.upload("one", id, AUDIO, "audio/webm", "thought", 1)["status"] == "ready"


def test_delete_wins_against_inflight_upload(store, monkeypatch):
    original = store.objects.write
    id = ident()
    reached, resume = threading.Event(), threading.Event()
    def delayed(key, data, generation, mime="application/json"):
        if key.endswith(id) and data:
            reached.set()
            assert resume.wait(5)
        original(key, data, generation, mime)
    monkeypatch.setattr(store.objects, "write", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(store.upload, "one", id, AUDIO, "audio/webm", "thought", 1)
        assert reached.wait(5)
        store.delete("one", id)
        resume.set()
        with pytest.raises(media.MediaError):
            future.result()
    assert store.objects.read(store.prefix("one") + id)[0] == b""
    assert store.list("one")["usage"]["count"] == 0
    with pytest.raises(media.MediaError):
        store.get("one", id)


def test_pagination_and_context(store):
    for id, context in [("1"*32,"note"),("2"*32,"note"),("3"*32,"thought")]:
        store.upload("one", id, AUDIO, "audio/webm", context, 1)
    first = store.list("one", "note", limit=1)
    assert first["nextCursor"] == "1"*32
    next_page = store.list("one", "note", cursor=first["nextCursor"], limit=1)
    assert [item["id"] for item in next_page["items"]] == ["2"*32]
    assert next_page["nextCursor"] is None
    assert next_page["usage"]["count"] == 3


def test_missing_storage_is_explicit_but_text_save_still_works(client):
    client.app.state.media_store = None
    headers = {"Authorization": "Bearer athlete"}
    assert client.get("/api/media", headers=headers).status_code == 503
    assert upload(client).json()["detail"] == media.UNAVAILABLE
    assert client.post("/api/notes", json={"title":"Text still works", "body":"No attachment"}, headers=headers).status_code == 200


def test_linking_requires_owned_ready_ids(client):
    id = ident()
    upload(client, id, owner="one")
    body = {"title":"Meal", "kind":"meal", "occurredAt":"2026-11-07T12:00:00Z", "mediaIds":[id]}
    assert client.post("/api/health-log", json=body, headers={"Authorization":"Bearer two"}).status_code == 400
    result = client.post("/api/health-log", json=body, headers={"Authorization":"Bearer one"})
    assert result.status_code == 200
    assert result.json()["data"]["mediaIds"] == [id]
    result = client.post("/api/notes", json={"title":"Thought", "body":"Details", "mediaIds":[id]}, headers={"Authorization":"Bearer one"})
    assert result.json()["mediaIds"] == [id]
    body["mediaIds"] = [id, id]
    assert client.post("/api/health-log", json=body, headers={"Authorization":"Bearer one"}).status_code == 400


def test_delete_cors_and_gateway_routes(client):
    result = client.options("/api/media/" + ident(), headers={"Origin":"http://localhost:3000", "Access-Control-Request-Method":"DELETE", "Access-Control-Request-Headers":"authorization"})
    assert result.status_code == 200
    assert "DELETE" in result.headers["access-control-allow-methods"]
    from pathlib import Path
    paths = json.loads((Path(__file__).resolve().parents[2] / "deploy/gateway.template.json").read_text())["paths"]
    for path, methods in [("/api/media", ["get"]), ("/api/media/{media_id}", ["put","delete"]), ("/api/media/{media_id}/content", ["get"])]:
        for method in methods:
            assert paths[path][method].get("security") is None  # inherits Firebase
        assert paths[path]["options"]["security"] == []


@pytest.mark.parametrize("uniform,prevention", [(False,"enforced"),(True,"inherited"),(False,"inherited")])
def test_storage_rejects_nonprivate_bucket(monkeypatch, uniform, prevention):
    from google.cloud import storage
    bucket = types.SimpleNamespace(reload=lambda **kw: None, iam_configuration=types.SimpleNamespace(uniform_bucket_level_access_enabled=uniform, public_access_prevention=prevention))
    monkeypatch.setattr(storage, "Client", lambda: types.SimpleNamespace(bucket=lambda name: bucket))
    with pytest.raises(media.MediaError) as error:
        media.GcsObjects("synthetic").bucket()
    assert error.value.status == 503


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("MEDIA_BUCKET", raising=False)
    assert media.build_media_store() is None


def test_parallel_upload_limit_and_slot_release(client):
    slots = client.app.state.media_upload_slots
    slots.acquire()
    slots.acquire()
    try:
        assert upload(client).status_code == 429
    finally:
        slots.release()
        slots.release()
    assert upload(client, data=b"bad").status_code == 415
    assert upload(client).status_code == 200


def test_private_storage_does_not_expose_urls_or_names(client):
    response = upload(client)
    assert response.status_code == 200
    assert not any(key in response.json() for key in ("url", "bucket", "owner", "filename", "sha256"))


def test_gcs_uses_generation_preconditions_and_private_cache_headers(monkeypatch):
    from google.cloud import storage
    calls = []
    class Blob:
        generation = 7
        def reload(self, **kwargs):
            calls.append(("reload",kwargs))
        def download_as_bytes(self, **kwargs):
            calls.append(("download",kwargs))
            return b"payload"
        def upload_from_string(self, data, **kwargs):
            calls.append(("upload",self.cache_control,kwargs))
    bucket = types.SimpleNamespace(reload=lambda **kw: None, iam_configuration=types.SimpleNamespace(uniform_bucket_level_access_enabled=True, public_access_prevention="enforced"), blob=lambda key: Blob())
    monkeypatch.setattr(storage, "Client", lambda: types.SimpleNamespace(bucket=lambda name: bucket))
    adapter = media.GcsObjects("synthetic")
    assert adapter.read("key") == (b"payload", 7)
    adapter.write("key", b"replacement", 7)
    assert calls[-2][1]["if_generation_match"] == 7
    assert calls[-1][1] == "no-store, private"
    assert calls[-1][2]["if_generation_match"] == 7


def test_delete_then_retry_before_original_finish_never_returns_false_success(store, monkeypatch):
    original = store.update
    id = ident()
    reached, resume = threading.Event(), threading.Event()
    def paused(owner, change):
        if change.__name__ == "finish":
            reached.set()
            assert resume.wait(5)
        return original(owner, change)
    monkeypatch.setattr(store, "update", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(store.upload, "one", id, AUDIO, "audio/webm", "thought", 1)
        assert reached.wait(5)
        store.delete("one", id)
        with pytest.raises(media.MediaError) as error:
            store.upload("one", id, AUDIO, "audio/webm", "thought", 1)
        assert error.value.status == 409
        assert store.list("one")["items"] == []
        resume.set()
        with pytest.raises(media.MediaError):
            future.result()
    assert store.list("one")["items"] == []
    assert store.objects.read(store.prefix("one") + id)[0] == b""


def test_reservation_identity_prevents_completion_of_replaced_reservation(store, monkeypatch):
    original = store.update
    def replace_before_finish(owner, change):
        if change.__name__ == "finish":
            def replace(index):
                next(iter(index["items"].values()))["reservation"] = "replacement"
            original(owner, replace)
        return original(owner, change)
    monkeypatch.setattr(store, "update", replace_before_finish)
    with pytest.raises(media.MediaError) as error:
        store.upload("one", ident(), AUDIO, "audio/webm", "thought", 1)
    assert error.value.status == 409
    assert store.list("one")["items"][0]["status"] == "pending"
    assert "reservation" not in store.list("one")["items"][0]


def test_bucket_privacy_is_revalidated(monkeypatch):
    from google.cloud import storage
    config = types.SimpleNamespace(uniform_bucket_level_access_enabled=True, public_access_prevention="enforced")
    reloads = []
    bucket = types.SimpleNamespace(reload=lambda **kw: reloads.append(True), iam_configuration=config)
    monkeypatch.setattr(storage, "Client", lambda: types.SimpleNamespace(bucket=lambda name: bucket))
    adapter = media.GcsObjects("synthetic")
    assert adapter.bucket() is bucket
    assert adapter.bucket() is bucket
    assert len(reloads) == 1
    config.public_access_prevention = "inherited"
    adapter._checked_at -= 61
    with pytest.raises(media.MediaError):
        adapter.bucket()
    assert len(reloads) == 2


def test_phone_jpeg_with_auxiliary_frame_has_actionable_error(client):
    frames = [Image.new("RGB", (40, 30), color) for color in ("red", "gray")]
    output = io.BytesIO()
    frames[0].save(output, format="MPO", save_all=True, append_images=frames[1:])
    result = upload(client, data=output.getvalue(), mime="image/jpeg")
    assert result.status_code == 415
    assert "extra image frames" in result.json()["detail"]
    # A browser-flattened standard JPEG passes the same strict server checks.
    clean = upload(client, data=photo("JPEG", (40, 30)), mime="image/jpeg")
    assert clean.status_code == 200
