"""Keep the checked-in gateway route/auth configuration in sync with the API."""

import importlib.util
import json
from pathlib import Path


V2 = Path(__file__).resolve().parents[2]


def test_gateway_template_matches_generated_routes():
    spec = importlib.util.spec_from_file_location("generate_gateway", V2 / "deploy/generate_gateway.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    expected = json.dumps(generator.generate(generator.PLACEHOLDER, generator.PROJECT_PLACEHOLDER), indent=2) + "\n"
    assert (V2 / "deploy/gateway.template.json").read_text(encoding="utf-8") == expected


def test_health_log_gateway_auth_and_preflight():
    template = json.loads((V2 / "deploy/gateway.template.json").read_text(encoding="utf-8"))
    operations = template["paths"]["/api/health-log"]
    assert operations["post"]["operationId"] == "post_health_log"
    assert operations["post"].get("security", template["security"]) == [{"firebase": []}]
    assert operations["options"]["security"] == []
    assert operations["options"]["operationId"] == "preflight_api_health_log"
