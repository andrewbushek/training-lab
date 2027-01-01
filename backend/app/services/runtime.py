"""Shared runtime security defaults for the API and its metadata."""

import os


def deployed() -> bool:
    return bool(os.getenv("K_SERVICE") or os.getenv("CLOUD_RUN_JOB"))


def auth_required() -> bool:
    # A Cloud Run deployment never inherits a local auth bypass. Live local
    # development also requires auth unless explicitly disabled in that shell.
    if deployed():
        return True
    setting = os.getenv("AUTH_REQUIRED", "").strip().lower()
    if setting in {"0", "false", "no"}:
        return False
    return bool(setting) or os.getenv("DATA_MODE", "demo").strip().lower() == "live"
