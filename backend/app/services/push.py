"""Web push: the notification for the morning brief and the Sunday review.

The message is encrypted for the one device that subscribed; the push service
(Apple, Google, Mozilla) cannot read it. Nothing is sent unless the server has
its own signing key pair configured.
"""

from __future__ import annotations

import json
import os
import re
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

MAX_DEVICES = 5
# Only real browser push services. A stored endpoint is a URL this server will
# post to, so it must never be an arbitrary address.
PUSH_HOSTS = re.compile(
    r"(?:[a-z0-9-]+\.)*push\.apple\.com|fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|(?:[a-z0-9-]+\.)+notify\.windows\.com"
)


class PushKeys(BaseModel):
    model_config = ConfigDict(extra="ignore")
    p256dh: str = Field(min_length=20, max_length=200, pattern=r"^[A-Za-z0-9_\-+/=]+$")
    auth: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_\-+/=]+$")


class Subscription(BaseModel):
    # PushSubscription.toJSON() also carries expirationTime; it is not needed.
    model_config = ConfigDict(extra="ignore")
    endpoint: str = Field(min_length=20, max_length=1000)
    keys: PushKeys


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(min_length=20, max_length=1000)


def public_key() -> str:
    return os.getenv("VAPID_PUBLIC_KEY", "").strip()


def _private_key() -> str:
    return os.getenv("VAPID_PRIVATE_KEY", "").strip()


def _subject() -> str:
    # Who runs this sender, as the push services require. The app's own address, never a person's email.
    return os.getenv("VAPID_SUBJECT", "").strip()


def configured() -> bool:
    return bool(public_key() and _private_key() and _subject().startswith("https://"))


def valid_endpoint(url: str) -> bool:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    host = parsed.hostname or ""
    return parsed.scheme == "https" and parsed.netloc == host and not parsed.fragment and bool(PUSH_HOSTS.fullmatch(host))


def send(subscriptions: list[dict], message: dict) -> tuple[int, list[str]]:
    """Send one message to every device. Returns how many went out and which endpoints are gone for good."""
    if not configured() or not subscriptions:
        return 0, []
    from pywebpush import WebPushException, webpush

    data = json.dumps(message, separators=(",", ":"))
    sent, gone = 0, []
    for row in subscriptions:
        endpoint = row.get("endpoint") or ""
        if not valid_endpoint(endpoint):
            gone.append(endpoint)
            continue
        try:
            webpush(
                subscription_info={"endpoint": endpoint, "keys": row.get("keys") or {}},
                data=data, vapid_private_key=_private_key(),
                # A fresh dict each time: the library adds its own fields to it.
                vapid_claims={"sub": _subject()}, ttl=6 * 3600, timeout=10,
            )
            sent += 1
        except WebPushException as exc:
            # 404 and 410 mean the device unsubscribed. Anything else may be temporary.
            if getattr(getattr(exc, "response", None), "status_code", None) in (404, 410):
                gone.append(endpoint)
        except Exception:
            # Never let a notification problem fail the job that wrote the brief.
            continue
    return sent, gone
