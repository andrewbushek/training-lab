"""Private, bounded attachments. No public URLs, transcription or inference.

All object operations are conditional writes. A per-owner index reserves quota
before bytes are written; failures remain visible as pending and are retryable.
Deleting replaces bytes with a zero-byte tombstone before releasing quota, so
an interrupted/concurrent PUT can never recreate a deleted recording.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import os
import re
import threading
import time
import uuid
import warnings
from datetime import datetime, timezone

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_DURATION_SECONDS = 300
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_ITEMS = 1000
MAX_DAILY_UPLOADS = 200
MAX_PIXELS = 20_000_000
CONTEXTS = {"note", "health", "coach", "plan", "settings", "thought"}
ID_RE = re.compile(r"^[a-f0-9]{32}$")
AUDIO_TYPES = {"audio/webm", "audio/mp4", "audio/ogg", "audio/wav", "audio/x-wav"}
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
UNAVAILABLE = "Private media storage is unavailable. Your recording or photo has not been saved."


class MediaError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(message)


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


def normalized_id(value: str) -> str:
    value = value.lower().replace("-", "")
    if not ID_RE.fullmatch(value):
        raise MediaError(400, "Invalid attachment ID.")
    return value


def content_type(value: str) -> str:
    return value.split(";", 1)[0].strip().lower()


def limits() -> dict:
    return {"maxAudioBytes": MAX_AUDIO_BYTES, "maxPhotoBytes": MAX_PHOTO_BYTES,
            "maxDurationSeconds": MAX_DURATION_SECONDS, "maxTotalBytes": MAX_TOTAL_BYTES,
            "maxItems": MAX_ITEMS, "maxDailyUploads": MAX_DAILY_UPLOADS}


def validate(data: bytes, mime: str, duration: float | None) -> tuple[bytes, str, str]:
    """Check bounded containers. Photos are decoded and stripped of all metadata.

    Audio stays original for playback; duration is client-reported, not a trusted
    server measurement. The byte cap is always enforced independently of it.
    """
    mime = content_type(mime)
    if mime not in AUDIO_TYPES | PHOTO_TYPES:
        raise MediaError(415, "Use JPEG, PNG, WebP, or a supported audio recording.")
    cap = MAX_PHOTO_BYTES if mime in PHOTO_TYPES else MAX_AUDIO_BYTES
    if not data or len(data) > cap:
        raise MediaError(413, "The attachment is empty or exceeds the upload size limit.")
    if mime in AUDIO_TYPES:
        if duration is None or not math.isfinite(duration) or not 0 < duration <= MAX_DURATION_SECONDS:
            raise MediaError(400, "Record up to five minutes at a time.")
        signatures = {
            "audio/webm": data.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in data[:4096],
            "audio/ogg": data.startswith(b"OggS") and (b"OpusHead" in data[:4096] or b"vorbis" in data[:4096]),
            "audio/mp4": len(data) > 12 and data[4:8] == b"ftyp",
            "audio/wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
            "audio/x-wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
        }
        if len(data) < 16 or not signatures[mime]:
            raise MediaError(415, "The audio file does not match its supported container type.")
        return data, "audio/wav" if mime == "audio/x-wav" else mime, "audio"
    try:
        from PIL import Image, ImageOps
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                expected = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[mime]
                if source.width * source.height > MAX_PIXELS:
                    raise MediaError(413, "Photo resolution is too large. Reload the app to resize it before upload, or export a smaller JPEG.")
                if source.format != expected or getattr(source, "n_frames", 1) != 1:
                    raise MediaError(415, "This photo contains an unsupported format or extra image frames. Reload the app to prepare a standard JPEG, or export it as JPEG.")
                source.load()
                picture = ImageOps.exif_transpose(source).convert("RGB")
                picture.thumbnail((2048, 2048))
                # New image has no EXIF, location, ICC, comments or text chunks.
                clean = Image.new("RGB", picture.size)
                clean.paste(picture)
                output = io.BytesIO()
                clean.save(output, format="JPEG", quality=88, optimize=True)
                result = output.getvalue()
                if len(result) > MAX_PHOTO_BYTES:
                    raise ValueError("Image too large")
                return result, "image/jpeg", "photo"
    except MediaError:
        raise
    except Exception:
        raise MediaError(415, "That image could not be safely read. Use a single JPEG, PNG or WebP photo.") from None


class GcsObjects:
    """Existing bucket only. Uses existing service identity; never provisions IAM."""
    def __init__(self, bucket_name: str):
        self.bucket_name = bucket_name
        self._bucket = None
        self._checked_at = 0.0
        self._lock = threading.Lock()

    def bucket(self):
        # Recheck boundedly rather than trusting initialization forever. On an
        # unavailable or newly non-private bucket, fail closed without changing it.
        if self._bucket is None or time.monotonic() - self._checked_at >= 60:
            with self._lock:
                if self._bucket is None or time.monotonic() - self._checked_at >= 60:
                    from google.cloud import storage
                    bucket = self._bucket or storage.Client().bucket(self.bucket_name)
                    bucket.reload(timeout=15)
                    if (not bucket.iam_configuration.uniform_bucket_level_access_enabled
                            or bucket.iam_configuration.public_access_prevention != "enforced"):
                        self._bucket = None
                        raise MediaError(503, UNAVAILABLE)
                    self._bucket = bucket
                    self._checked_at = time.monotonic()
        return self._bucket

    def read(self, key: str) -> tuple[bytes, int]:
        from google.api_core.exceptions import NotFound, PreconditionFailed
        blob = self.bucket().blob(key)
        try:
            blob.reload(timeout=15)
            generation = int(blob.generation)
            data = blob.download_as_bytes(if_generation_match=generation, timeout=30)
            return data, generation
        except NotFound:
            raise Missing from None
        except PreconditionFailed:
            raise Conflict from None

    def write(self, key: str, data: bytes, generation: int, mime: str = "application/json"):
        from google.api_core.exceptions import PreconditionFailed
        blob = self.bucket().blob(key)
        blob.cache_control = "no-store, private"
        try:
            blob.upload_from_string(data, content_type=mime, if_generation_match=generation, timeout=30)
        except PreconditionFailed:
            raise Conflict from None


class MemoryObjects:
    """Synthetic tests only; never selected by environment configuration."""
    def __init__(self):
        self.objects = {}
        self.lock = threading.Lock()

    def read(self, key):
        with self.lock:
            if key not in self.objects:
                raise Missing
            return self.objects[key]

    def write(self, key, data, generation, mime="application/json"):
        with self.lock:
            current = self.objects.get(key)
            if (current[1] if current else 0) != generation:
                raise Conflict
            self.objects[key] = (data, generation + 1)


class PrivateMediaStore:
    def __init__(self, objects):
        self.objects = objects

    @staticmethod
    def prefix(owner):
        return "training-lab-media/v1/" + hashlib.sha256(owner.encode()).hexdigest() + "/"

    def read_index(self, owner):
        try:
            data, generation = self.objects.read(self.prefix(owner) + "index.json")
            index = json.loads(data)
            if not isinstance(index, dict) or not isinstance(index.get("items"), dict):
                raise MediaError(503, UNAVAILABLE)
            return index, generation
        except Missing:
            return {"items": {}, "daily": {}}, 0

    def update(self, owner, change):
        for _ in range(8):
            try:
                index, generation = self.read_index(owner)
                result = change(index)
                self.objects.write(self.prefix(owner) + "index.json", json.dumps(index, separators=(",", ":")).encode(), generation)
                return result
            except Conflict:
                continue
        raise MediaError(409, "Storage is busy. Please retry.")

    @staticmethod
    def public(item):
        return {key: value for key, value in item.items() if key not in {"sha256", "reservation"}}

    def list(self, owner, context=None, cursor=None, limit=50):
        index, _ = self.read_index(owner)
        items = list(index["items"].values())
        usage = {"bytes": sum(item["bytes"] for item in items), "count": len(items)}
        selected = sorted((item for item in items if not context or item["context"] == context), key=lambda item: item["id"])
        if cursor:
            selected = [item for item in selected if item["id"] > cursor]
        page = selected[:limit]
        return {"available": True, "items": [self.public(item) for item in page],
                "nextCursor": page[-1]["id"] if len(selected) > limit else None,
                "usage": usage, "limits": limits()}

    def upload(self, owner, ident, data, mime, context, duration):
        ident = normalized_id(ident)
        if context not in CONTEXTS:
            raise MediaError(400, "Invalid attachment context.")
        fingerprint = hashlib.sha256(data).hexdigest()
        clean, mime, kind = validate(data, mime, duration)
        now = datetime.now(timezone.utc)
        item = {"id": ident, "kind": kind, "contentType": mime, "bytes": len(clean),
                "createdAt": now.isoformat(), "context": context, "status": "pending", "sha256": fingerprint, "reservation": uuid.uuid4().hex}
        if kind == "audio":
            item["durationSeconds"] = duration
        today = now.date().isoformat()

        def reserve(index):
            existing = index["items"].get(ident)
            if existing:
                if any(existing.get(k) != item.get(k) for k in ("sha256", "context", "durationSeconds", "kind")):
                    raise MediaError(409, "This attachment ID already belongs to a different upload.")
                if existing["status"] == "deleting":
                    raise MediaError(409, "This attachment is being deleted.")
                return copy.deepcopy(existing)
            if len(index["items"]) >= MAX_ITEMS or sum(row["bytes"] for row in index["items"].values()) + len(clean) > MAX_TOTAL_BYTES:
                raise MediaError(413, "Private media storage is full. Delete some attachments before saving more.")
            daily = index.get("daily", {})
            count = daily.get("count", 0) if daily.get("date") == today else 0
            if count >= MAX_DAILY_UPLOADS:
                raise MediaError(429, "Daily attachment limit reached. Please try again tomorrow.")
            index["daily"] = {"date": today, "count": count + 1}
            index["items"][ident] = item
            return copy.deepcopy(item)

        key = self.prefix(owner) + ident
        # Deleted UUIDs are never reusable. Check before reserving quota, then
        # check again on a create conflict to cover concurrent deletion.
        try:
            existing_data, _ = self.objects.read(key)
            if not existing_data:
                raise MediaError(409, "That attachment was deleted. Start a new recording or photo.")
        except Missing:
            pass
        reserved = self.update(owner, reserve)
        if reserved["status"] == "ready":
            return self.public(reserved)
        try:
            self.objects.write(key, clean, 0, mime)
        except Conflict:
            existing, _ = self.objects.read(key)
            if existing != clean:
                def undo_reservation(index):
                    current = index["items"].get(ident)
                    if current and current.get("reservation") == reserved["reservation"] and current["status"] == "pending":
                        index["items"].pop(ident)
                self.update(owner, undo_reservation)
                raise MediaError(409, "That upload was deleted or changed. Start a new recording or photo.") from None

        def finish(index):
            current = index["items"].get(ident)
            if not current or current["status"] == "deleting" or current.get("reservation") != reserved["reservation"]:
                raise MediaError(409, "This attachment was deleted during upload.")
            current["status"] = "ready"
            return self.public(current)
        return self.update(owner, finish)

    def get(self, owner, ident):
        ident = normalized_id(ident)
        index, _ = self.read_index(owner)
        item = index["items"].get(ident)
        if not item:
            raise MediaError(404, "Attachment not found.")
        if item["status"] != "ready":
            raise MediaError(409, "This attachment has not finished saving.")
        try:
            data, _ = self.objects.read(self.prefix(owner) + ident)
        except Missing:
            raise MediaError(404, "Attachment not found.") from None
        if not data:
            raise MediaError(404, "Attachment not found.")
        return item, data

    def validate_ids(self, owner, ids):
        if not ids:
            return
        index, _ = self.read_index(owner)
        for ident in ids:
            item = index["items"].get(normalized_id(ident))
            if not item or item["status"] != "ready":
                raise MediaError(400, "Save each attachment before linking it to an entry.")

    def delete(self, owner, ident):
        ident = normalized_id(ident)
        def mark(index):
            item = index["items"].get(ident)
            if item:
                item["status"] = "deleting"
            return bool(item)
        if not self.update(owner, mark):
            return
        key = self.prefix(owner) + ident
        for _ in range(8):
            try:
                try:
                    _, generation = self.objects.read(key)
                except Missing:
                    generation = 0
                self.objects.write(key, b"", generation, "application/octet-stream")
                break
            except Conflict:
                continue
        else:
            raise MediaError(409, "Storage is busy. Retry deletion.")
        self.update(owner, lambda index: index["items"].pop(ident, None))


def build_media_store():
    bucket = os.getenv("MEDIA_BUCKET", "").strip()
    # Fail closed unless explicitly configured. Never falls back to public
    # Firebase storage, an in-memory store, or Cloud Run's ephemeral filesystem.
    return PrivateMediaStore(GcsObjects(bucket)) if bucket else None
