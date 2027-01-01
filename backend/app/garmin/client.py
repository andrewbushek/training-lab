"""Token exchange and GET wrapper.

Mirrors garmin/connect-personal-api-python:

- POST the token URL with `Authorization: ApiKey <key>`
- Treat a raw JWT body as the bearer token
- Call data endpoints with `Authorization: Bearer <token>`
- Reuse a cached token until it is inside an hour of expiry

This module does not log the key, the token, or Authorization headers.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum

import httpx

log = logging.getLogger("traininglab.garmin")

TOKEN_URL = (
    "https://personal.connectapi.garmin.com"
    "/personalapitoken-service/personal-api/personal-api-key/token"
)
API_ROOT = "https://personal.connectapi.garmin.com"
REFRESH_MARGIN_SECONDS = 3600


class GarminFailureStage(str, Enum):
    TOKEN_EXCHANGE = "token_exchange"
    DATA_READ = "data_read"


class GarminPersonalApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None, path: str | None = None, stage: GarminFailureStage | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.path = path
        self.stage = stage


class SyncStopReason(str, Enum):
    RATE_LIMITED = "rate_limited"
    REQUEST_BUDGET = "request_budget"
    DEADLINE = "deadline"


class SyncStopped(GarminPersonalApiError):
    def __init__(self, reason: SyncStopReason, retry_after_seconds: int | None = None):
        super().__init__("Sync stopped at a safe boundary.", status_code=429 if reason is SyncStopReason.RATE_LIMITED else None)
        self.reason = reason
        self.retry_after_seconds = retry_after_seconds


def _setting(name: str, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        return default
    return min(maximum, max(minimum, value)) if math.isfinite(value) else default


def retry_after_seconds(value: str | None, now: datetime | None = None) -> int:
    """Parse only seconds or HTTP-date; never retain/log the raw header."""
    fallback = int(_setting("SYNC_DEFAULT_COOLDOWN_SECONDS", 900, 60, 86400))
    try:
        seconds = float(value or "")
    except ValueError:
        try:
            when = parsedate_to_datetime(value or "")
            seconds = (when - (now or datetime.now(timezone.utc))).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return fallback
    if not math.isfinite(seconds) or seconds <= 0:
        return fallback
    return max(60, min(30 * 86400, math.ceil(seconds)))


class SyncBudget:
    """Conservative app limits, not a statement of Garmin's published quota."""

    def __init__(self, interval: float | None = None, max_requests: int | None = None, deadline: float | None = None, clock=None, sleep=None):
        production = bool(os.getenv("K_SERVICE")) or os.getenv("DATA_MODE", "demo").lower() == "live"
        self.interval = interval if interval is not None else _setting("SYNC_REQUEST_INTERVAL_SECONDS", 1 if production else 0, 0, 10)
        self.max_requests = max_requests if max_requests is not None else int(_setting("SYNC_MAX_REQUESTS", 80, 1, 80))
        self.duration = deadline if deadline is not None else _setting("SYNC_DEADLINE_SECONDS", 480, 1, 480)
        self.clock = clock or time.monotonic
        self.sleep = sleep or time.sleep
        self.started = self.clock()
        self.last_request: float | None = None
        self.count = 0
        self.stopped: SyncStopped | None = None

    def elapsed(self) -> float:
        return self.clock() - self.started

    def stop(self, reason: SyncStopReason, retry: int | None = None):
        self.stopped = SyncStopped(reason, retry)
        raise self.stopped

    def before_request(self) -> float:
        if self.stopped:
            raise self.stopped
        if self.count >= self.max_requests:
            self.stop(SyncStopReason.REQUEST_BUDGET)
        now = self.clock()
        wait = max(0, self.interval - (now - self.last_request)) if self.last_request is not None else 0
        if now - self.started + wait >= self.duration:
            self.stop(SyncStopReason.DEADLINE)
        if wait:
            self.sleep(wait)
        self.last_request = self.clock()
        if self.last_request - self.started >= self.duration:
            self.stop(SyncStopReason.DEADLINE)
        self.count += 1
        return min(30, self.duration - (self.last_request - self.started))


@dataclass
class BearerToken:
    access_token: str
    expires_at: float

    def fresh(self, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        return self.expires_at - current > REFRESH_MARGIN_SECONDS


def _b64url_json(segment: str) -> dict:
    padded = segment + "=" * (-len(segment) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise GarminPersonalApiError("Token response was not a JWT with an exp claim.") from exc
    if not isinstance(data, dict):
        raise GarminPersonalApiError("Token response was not a JWT with an exp claim.")
    return data


def expires_from_jwt(token: str) -> float:
    parts = token.split(".")
    if len(parts) < 2:
        raise GarminPersonalApiError("Token response was not a JWT with an exp claim.")
    payload = _b64url_json(parts[1])
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        raise GarminPersonalApiError("Token response was not a JWT with an exp claim.")
    return float(exp)


def parse_token_response(body: str, now: float | None = None) -> BearerToken:
    text = (body or "").strip()
    if not text:
        raise GarminPersonalApiError("Token endpoint returned an empty body.")
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GarminPersonalApiError("Token endpoint returned invalid JSON.") from exc
        text = str(payload.get("access_token") or payload.get("token") or "").strip()
        if not text:
            raise GarminPersonalApiError("Token endpoint JSON did not include a token.")
    expires = expires_from_jwt(text)
    current = time.time() if now is None else now
    if expires <= current:
        raise GarminPersonalApiError("Token endpoint returned an already expired token.")
    return BearerToken(access_token=text, expires_at=expires)


def key_fingerprint(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


class PersonalApiClient:
    """Pull-only client. Pass a key only into obtain_token."""

    def __init__(self, http: httpx.Client | None = None, timeout: float = 30, budget: SyncBudget | None = None):
        self._http = http or httpx.Client(timeout=timeout)
        self._owns_client = http is None
        self._token: BearerToken | None = None
        self._key_for_refresh: str | None = None
        self.budget = budget or SyncBudget()

    @property
    def request_count(self) -> int:
        return self.budget.count

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        timeout = self.budget.before_request()
        try:
            with self._http.stream(method, url, timeout=timeout, **kwargs) as response:
                if response.status_code == 429:
                    self.budget.stop(SyncStopReason.RATE_LIMITED, retry_after_seconds(response.headers.get("Retry-After")))
                body = bytearray()
                # Error bodies are never needed. Check each success-body chunk so
                # a slow streaming response cannot evade the overall deadline.
                if response.status_code < 400:
                    for chunk in response.iter_bytes():
                        if self.budget.clock() - self.budget.started >= self.budget.duration:
                            self.budget.stop(SyncStopReason.DEADLINE)
                        body.extend(chunk)
                headers = {key: value for key, value in response.headers.items() if key.lower() not in {"content-encoding", "content-length"}}
                result = httpx.Response(response.status_code, headers=headers, content=bytes(body), request=response.request)
        except httpx.HTTPError:
            if self.budget.clock() - self.budget.started >= self.budget.duration:
                self.budget.stop(SyncStopReason.DEADLINE)
            raise
        if self.budget.clock() - self.budget.started >= self.budget.duration:
            self.budget.stop(SyncStopReason.DEADLINE)
        return result

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> "PersonalApiClient":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def obtain_token(self, api_key: str) -> BearerToken:
        if not api_key or not api_key.strip():
            raise GarminPersonalApiError("Garmin Personal API key is empty.")
        key = api_key.strip()
        try:
            response = self._request("POST", TOKEN_URL, headers={"Authorization": f"ApiKey {key}"})
        except httpx.HTTPError as exc:
            raise GarminPersonalApiError("Token request failed before a response.", stage=GarminFailureStage.TOKEN_EXCHANGE) from None
        if response.status_code >= 400:
            raise GarminPersonalApiError(
                f"Token request failed ({response.status_code}).",
                status_code=response.status_code,
                path="/personalapitoken-service/personal-api/personal-api-key/token",
                stage=GarminFailureStage.TOKEN_EXCHANGE,
            )
        token = parse_token_response(response.text)
        self._token = token
        self._key_for_refresh = key
        log.info("Obtained a Garmin bearer token. Expires at %s.", int(token.expires_at))
        return token

    def use_token(self, token: BearerToken) -> None:
        self._token = token

    def token(self) -> BearerToken | None:
        return self._token

    def ensure_token(self) -> BearerToken:
        if self._token and self._token.fresh():
            return self._token
        if not self._key_for_refresh:
            raise GarminPersonalApiError("No cached Garmin token and no key is loaded on the server.")
        return self.obtain_token(self._key_for_refresh)

    def get(self, path: str, params: dict | None = None, retry_auth: bool = True, raw: bool = False):
        if not path.startswith("/") or path.startswith("//"):
            raise GarminPersonalApiError("Garmin requests require a relative API path.")
        token = self.ensure_token()
        url = API_ROOT + path
        try:
            response = self._request("GET", url, params=params, headers={"Authorization": f"Bearer {token.access_token}"} | ({"Accept": "application/zip, application/x-zip-compressed, application/octet-stream, */*;q=0.5"} if raw else {}))
        except httpx.HTTPError as exc:
            raise GarminPersonalApiError("Garmin data request failed before a response.", path=path, stage=GarminFailureStage.DATA_READ) from None
        if response.status_code == 401 and retry_auth and self._key_for_refresh:
            self.obtain_token(self._key_for_refresh)
            return self.get(path, params=params, retry_auth=False, raw=raw)
        if response.status_code >= 400:
            raise GarminPersonalApiError(
                f"Garmin data request failed ({response.status_code}).",
                status_code=response.status_code,
                path=path,
                stage=GarminFailureStage.DATA_READ,
            )
        if raw:
            return response.content
        if not response.content:
            return None
        try:
            return response.json()
        except json.JSONDecodeError as exc:
            raise GarminPersonalApiError("Garmin data request did not return JSON.", path=path, stage=GarminFailureStage.DATA_READ) from None

    def search_activities(self, start: int = 0, limit: int = 20, start_date: str | None = None, end_date: str | None = None):
        params: dict = {"start": start, "limit": limit}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        return self.get("/activitylist-service/activities/search/activities", params)

    def get_activity(self, activity_id: int):
        return self.get(f"/activity-service/activity/{activity_id}")

    def get_activity_splits(self, activity_id: int):
        return self.get(f"/activity-service/activity/{activity_id}/splits")

    def get_activity_details(self, activity_id: int, route: bool = False):
        """Samples along the way, without the route. With `route`, ask for it too by saying how many points to send."""
        return self.get(f"/activity-service/activity/{activity_id}/details", {"maxChartSize": 100, "maxPolylineSize": 4000} if route else None)

    def get_recording(self, activity_id: int) -> bytes:
        """The file that was uploaded, mostly a zip. Garmin refuses a request that doesn't accept its kind."""
        return self.get(f"/download-service/files/activity/{activity_id}", raw=True)

    def get_sleep_summaries(self, start_date: str, end_date: str):
        return self.get(
            "/sleep-service/sleep/dailySleepSummariesByDate",
            {"startDate": start_date, "endDate": end_date},
        )

    def get_daily_summaries(self, start_date: str, end_date: str):
        return self.get(
            "/usersummary-service/v2/dailysummaries",
            {"startDate": start_date, "endDate": end_date},
        )

    def get_hrv_summaries(self, start_date: str, end_date: str):
        return self.get(f"/hrv-service/hrv/daily/{start_date}/{end_date}")

    def get_body_battery(self, start_date: str, end_date: str):
        return self.get(
            "/wellness-service/wellness/bodyBattery/reports/daily",
            {"startDate": start_date, "endDate": end_date},
        )

    def get_hydration(self, start_date: str, end_date: str):
        return self.get(f"/usersummary-service/stats/hydration/daily/{start_date}/{end_date}")

    def get_spo2(self, calendar_date: str):
        return self.get(f"/wellness-service/wellness/daily/spo2acclimation/{calendar_date}")

    def get_fitness_age(self, calendar_date: str):
        return self.get(f"/fitnessage-service/fitnessage/v2/{calendar_date}")

    def get_optional(self, path: str, params: dict | None = None):
        """Best-effort read for endpoints that are not in the official wrapper table."""
        try:
            return self.get(path, params), None
        except GarminPersonalApiError as exc:
            if isinstance(exc, SyncStopped) or exc.status_code in {401, 403}:
                raise
            return None, {"path": path, "status": exc.status_code, "error": str(exc)[:160]}
