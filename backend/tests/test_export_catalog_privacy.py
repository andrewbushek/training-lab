"""Static samples must never absorb an existing local profile or note overlay."""
import json
from pathlib import Path

from app import export_catalog


def test_export_always_uses_fresh_overlay_and_preserves_synthetic_output(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_MODE", "demo")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("K_SERVICE", raising=False)
    stale = tmp_path / "training-lab-export-overlay.json"
    stale.write_text(json.dumps({"athlete": {"name": "PRIVATE TEST SENTINEL"}, "notes": [{"body": "PRIVATE TEST SENTINEL"}]}))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    observed = []
    real_store = export_catalog.demo_store
    def checked_store(overlay):
        observed.append(overlay)
        assert overlay != stale
        assert not overlay.exists()
        assert overlay.parent != tmp_path
        return real_store(overlay)
    monkeypatch.setattr(export_catalog, "demo_store", checked_store)
    output = tmp_path / "output" / "catalog.json"
    monkeypatch.setattr(export_catalog, "OUT", output)
    export_catalog.main()
    assert len(observed) == 1
    assert not observed[0].parent.exists()
    assert stale.exists()
    fixtures = Path(__file__).resolve().parents[2] / "frontend/data"
    for name in ("catalog.json", "activity-details.json"):
        actual = output.with_name(name).read_text()
        assert "PRIVATE TEST SENTINEL" not in actual
        assert json.loads(actual) == json.loads((fixtures / name).read_text())
