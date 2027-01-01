"""Where the Garmin Personal API key is allowed to live.

Production: Google Secret Manager. The Cloud Run service account reads
`GARMIN_PERSONAL_API_KEY`. The payload is not logged.

Local development: the environment variable with that same name, set in the
shell, never committed. Demo mode does not read it for sync.
"""

from __future__ import annotations

import logging
import os

from app.services.runtime import deployed

log = logging.getLogger("traininglab.secrets")

SECRET_ID_DEFAULT = "GARMIN_PERSONAL_API_KEY"


def gcp_project() -> str:
    return os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCP_PROJECT") or ""


def secret_id() -> str:
    return os.getenv("GARMIN_SECRET_ID") or SECRET_ID_DEFAULT


def _env_key() -> str:
    return (os.getenv("GARMIN_PERSONAL_API_KEY") or "").strip()


def _source() -> str:
    source = os.getenv("SECRET_SOURCE", "auto").strip().lower()
    if source not in {"auto", "env", "gcp"}:
        raise RuntimeError("Unsupported Garmin secret source.")
    if deployed():
        if source == "env":
            raise RuntimeError("Cloud Run requires Secret Manager credentials.")
        return "gcp"
    return source


def secret_status() -> dict:
    """Report whether a key is configured. Never include the key."""
    project = gcp_project()
    try:
        source = _source()
    except RuntimeError:
        return {"secretConfigured": False, "secretSource": "none"}
    if source == "env":
        present = bool(_env_key())
        return {"secretConfigured": present, "secretSource": "env" if present else "none"}
    if source == "gcp" and not project:
        return {"secretConfigured": False, "secretSource": "secret-manager"}
    if project and source in {"auto", "gcp"}:
        found, problem = _secret_exists(project, secret_id())
        if found:
            return {"secretConfigured": True, "secretSource": "secret-manager"}
        return {"secretConfigured": False, "secretSource": "secret-manager", "secretNote": problem}
    if _env_key():
        return {"secretConfigured": True, "secretSource": "env"}
    if project:
        return {"secretConfigured": False, "secretSource": "secret-manager", "secretNote": "Secret was not readable."}
    return {"secretConfigured": False, "secretSource": "none"}


def load_garmin_api_key() -> str:
    """Return the key for a live sync. Callers must not log the result."""
    source = _source()
    project = gcp_project()
    if source == "env" or (source == "auto" and not project):
        key = _env_key()
        if not key:
            raise RuntimeError(
                "GARMIN_PERSONAL_API_KEY is not set. On a laptop, export that variable in the shell. "
                "On Cloud Run, create the Secret Manager secret and do not put the key in the image."
            )
        return key
    key = _access_secret(project, secret_id())
    if not key:
        raise RuntimeError(
            f"Secret {secret_id()} in project {project or '(missing project)'} was empty or unreadable."
        )
    return key


def _secret_exists(project: str, name: str) -> tuple[bool, str]:
    try:
        from google.cloud import secretmanager
    except ImportError:
        return False, "google-cloud-secret-manager is not installed."
    try:
        client = secretmanager.SecretManagerServiceClient()
        # secretAccessor grants versions.access, but does not grant secrets.get.
        # Check the same operation sync needs and discard the payload here.
        response = client.access_secret_version(request={"name": f"projects/{project}/secrets/{name}/versions/latest"})
        return (True, "") if response.payload.data else (False, "Secret version was empty.")
    except Exception:
        log.info("Secret Manager access check failed.")
        return False, "Secret Manager could not read the secret version."


def _access_secret(project: str, name: str) -> str:
    if not project:
        raise RuntimeError("GCP project is not set. Set GOOGLE_CLOUD_PROJECT on the service.")
    try:
        from google.cloud import secretmanager
    except ImportError as exc:
        raise RuntimeError("google-cloud-secret-manager is not installed.") from exc
    client = secretmanager.SecretManagerServiceClient()
    resource = f"projects/{project}/secrets/{name}/versions/latest"
    response = client.access_secret_version(request={"name": resource})
    return response.payload.data.decode("utf-8").strip()
