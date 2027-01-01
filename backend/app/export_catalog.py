"""Write the bundled API responses the frontend can render with no server."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.main import create_app
from app.store.memory import demo_store

OUT = Path(__file__).resolve().parents[2] / "frontend" / "data" / "catalog.json"


def _without_places(value):
    """Photos and place names come only from the API, never from the website's own files."""
    if isinstance(value, dict):
        return {key: None if key in ("scene", "trainingScene") else _without_places(item) for key, item in value.items()}
    return [_without_places(item) for item in value] if isinstance(value, list) else value


def _export(overlay: Path) -> None:
    store = demo_store(overlay)
    client = TestClient(create_app(store))
    catalog = {
        "meta": client.get("/api/meta").json(),
        "today": client.get("/api/today").json(),
        "activities": client.get("/api/activities").json(),
        "load": client.get("/api/load?days=126").json(),
        "fitness": client.get("/api/fitness").json(),
        "recovery": client.get("/api/recovery?days=70").json(),
        "plan": client.get("/api/plan").json(),
        "settings": client.get("/api/settings").json(),
        "notes": client.get("/api/notes").json(),
    }
    details = {}
    for row in catalog["activities"]["activities"]:
        details[row["id"]] = client.get(f"/api/activities/{row['id']}").json()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(_without_places(catalog)), encoding="utf-8")
    # Detailed routes/charts are only loaded by the activity detail screen.
    OUT.with_name("activity-details.json").write_text(json.dumps(_without_places(details)), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


def main() -> None:
    # Never reuse a developer demo overlay: it may contain a private profile/note.
    with TemporaryDirectory(prefix="training-lab-export-") as directory:
        _export(Path(directory) / "empty-overlay.json")


if __name__ == "__main__":
    main()
