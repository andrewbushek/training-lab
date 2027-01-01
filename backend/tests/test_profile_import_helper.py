"""Private migration helper tests use synthetic payloads and never contact Google."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import types

import pytest


@pytest.fixture
def helper(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / "scripts" / "import_profile.py"
    spec = importlib.util.spec_from_file_location("private_import_helper", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    payload = tmp_path / "profile.json"
    raw = json.dumps({"schemaVersion": 1, "athlete": {"name": "Private synthetic marker", "currentAge": 42}}).encode()
    payload.write_bytes(raw)
    args = [str(path), "--file", str(payload), "--project", "synthetic-project", "--uid", "synthetic-uid", "--expected-email", "owner@example.test", "--expected-sha256", hashlib.sha256(raw).hexdigest()]
    monkeypatch.setattr(sys, "argv", args)
    return module, args, payload


def test_dry_run_prints_only_destination_and_fields_without_google(helper, monkeypatch, capsys):
    module, _, _ = helper
    monkeypatch.setitem(sys.modules, "firebase_admin", None)
    module.main()
    output = capsys.readouterr().out
    assert "Private synthetic marker" not in output and '"currentAge": 42' not in output
    result = json.loads(output)
    assert result["mode"] == "dry-run" and result["project"] == "synthetic-project"
    assert result["document"] == "profiles/" + module.profile_key("synthetic-uid")
    assert result["fields"] == ["currentAge", "name"]


def test_digest_mismatch_stops_before_google(helper, monkeypatch, capsys):
    module, _, payload = helper
    payload.write_text('{"modified":true}')
    monkeypatch.setitem(sys.modules, "firebase_admin", None)
    with pytest.raises(SystemExit, match="digest does not match"):
        module.main()
    assert capsys.readouterr().out == ""


def test_write_requires_exact_verified_google_identity(helper, monkeypatch):
    module, args, _ = helper
    args.append("--write")
    user = types.SimpleNamespace(disabled=False, email_verified=True, email="different@example.test", provider_data=[types.SimpleNamespace(provider_id="google.com")])
    admin = types.ModuleType("firebase_admin")
    admin.initialize_app = lambda **kwargs: object()
    admin.auth = types.SimpleNamespace(get_user=lambda uid, app: user)
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    with pytest.raises(SystemExit, match="could not be confirmed"):
        module.main()


def test_write_is_bound_to_reviewed_project_uid_and_create_only(helper, monkeypatch, capsys):
    module, args, _ = helper
    args.append("--write")
    user = types.SimpleNamespace(disabled=False, email_verified=True, email="owner@example.test", provider_data=[types.SimpleNamespace(provider_id="google.com")])
    admin = types.ModuleType("firebase_admin")
    def initialize_app(**kwargs):
        assert kwargs["options"] == {"projectId": "synthetic-project"}
        return "synthetic-app"
    def get_user(uid, app):
        assert uid == "synthetic-uid" and app == "synthetic-app"
        return user
    admin.initialize_app = initialize_app
    admin.auth = types.SimpleNamespace(get_user=get_user)
    monkeypatch.setitem(sys.modules, "firebase_admin", admin)
    from google.cloud import firestore
    monkeypatch.setattr(firestore, "Client", lambda project: project)
    captured = []
    class Store:
        def __init__(self, source): assert source.db == "synthetic-project"
        def update(self, uid, patch, *, create_only): captured.append((uid, patch, create_only))
    monkeypatch.setattr(module, "ProfileStore", Store)
    module.main()
    assert captured == [("synthetic-uid", {"name": "Private synthetic marker", "currentAge": 42}, True)]
    assert "Private synthetic marker" not in capsys.readouterr().out
