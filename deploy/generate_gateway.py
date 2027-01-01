"""Generate an OpenAPI 2 gateway config locally; never contacts Google Cloud.

Uses AST rather than importing the backend (which initializes storage).
The checked-in output deliberately contains an unusable backend placeholder.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

V2 = Path(__file__).resolve().parents[1]
PLACEHOLDER = "https://REPLACE_WITH_PRIVATE_CLOUD_RUN_SERVICE_URL.invalid"
PROJECT_PLACEHOLDER = "REPLACE_WITH_FIREBASE_PROJECT_ID"
# Reviewed routes that must never be published on the gateway. The scheduled
# jobs call these on Cloud Run directly with their own service account.
NOT_ON_GATEWAY = {"/internal/sync", "/internal/brief", "/internal/review"}


def generate(run_url: str, project: str) -> dict:
    parsed = urlsplit(run_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
        raise ValueError("Run URL must be an HTTPS service origin without a path, credentials, query, or fragment")
    run_url = run_url.rstrip("/")
    paths = {}
    source = ast.parse((V2 / "backend/app/main.py").read_text(encoding="utf-8"))
    for node in ast.walk(source):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name) and dec.func.value.id == "app"
                    and dec.func.attr in {"get", "post", "put", "patch", "delete", "head"}):
                continue
            path = ast.literal_eval(dec.args[0])
            if path in NOT_ON_GATEWAY:
                continue
            if not path.startswith("/api/"):
                raise ValueError(f"Review non-API route before exposing it: {path}")
            operation = {
                "operationId": node.name,
                "responses": {"200": {"description": "Backend response"}},
            }
            if path == "/api/sync":
                operation["x-google-backend"] = {
                    "address": run_url, "jwt_audience": run_url,
                    "path_translation": "APPEND_PATH_TO_ADDRESS", "deadline": 600.0,
                }
            if path in {"/api/season", "/api/runs/read"}:
                # Coach writes a whole season, or reads a batch of runs, in one answer; allow well past the 60 s default.
                operation["x-google-backend"] = {
                    "address": run_url, "jwt_audience": run_url,
                    "path_translation": "APPEND_PATH_TO_ADDRESS", "deadline": 180.0,
                }
            paths.setdefault(path, {})[dec.func.attr] = operation
    if not paths or "/api/sync" not in paths:
        raise ValueError("Expected API route declarations are missing")
    for path, operations in paths.items():
        names = re.findall(r"\{([^{}]+)\}", path)
        if names:
            operations["parameters"] = [
                {"name": name, "in": "path", "required": True, "type": "string"}
                for name in names
            ]
        operations["options"] = {
            "operationId": "preflight_" + re.sub(r"[^a-zA-Z0-9]+", "_", path).strip("_"),
            "security": [],
            "responses": {"200": {"description": "CORS preflight handled by backend"}},
        }
    return {
        "swagger": "2.0",
        "info": {"title": "Training Lab API", "version": "2.0.0"},
        "schemes": ["https"],
        "produces": ["application/json"],
        "x-google-allow": "configured",
        "x-google-backend": {
            "address": run_url, "jwt_audience": run_url,
            "path_translation": "APPEND_PATH_TO_ADDRESS", "deadline": 60.0,
        },
        "securityDefinitions": {"firebase": {
            "type": "oauth2", "flow": "implicit", "authorizationUrl": "", "scopes": {},
            "x-google-issuer": f"https://securetoken.google.com/{project}",
            "x-google-jwks_uri": "https://www.googleapis.com/service_accounts/v1/metadata/x509/securetoken@system.gserviceaccount.com",
            "x-google-audiences": project,
            "x-google-jwt-locations": [{"header": "Authorization", "value_prefix": "Bearer "}],
        }},
        "security": [{"firebase": []}],
        "paths": dict(sorted(paths.items())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-url", default=PLACEHOLDER)
    parser.add_argument("--project", default=PROJECT_PLACEHOLDER)
    parser.add_argument("--output", type=Path, default=V2 / "deploy/gateway.template.json")
    parser.add_argument("--check", action="store_true", help="Fail if output differs; do not write")
    args = parser.parse_args()
    if args.run_url != PLACEHOLDER and args.project == PROJECT_PLACEHOLDER:
        raise SystemExit("Supply the explicitly verified Firebase project with --project")
    content = json.dumps(generate(args.run_url, args.project), indent=2) + "\n"
    if args.check:
        if args.output.read_text(encoding="utf-8") != content:
            raise SystemExit("Gateway output is stale; regenerate after reviewing route changes")
    else:
        args.output.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
