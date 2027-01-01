"""Training Lab API.

The browser talks only to this process. Garmin credentials stay here.
"""

from __future__ import annotations

import logging
import asyncio
import base64
import json
import os
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from copy import copy

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from app.domain import vo2 as vo2_estimate
from app.domain.athlete import default_athlete
from app.domain.profile import SettingsPatch, ProfileImport, normalized_profile_patch
from app.domain.plan_preferences import PlanPreferences
from app.domain.scenery import photo_file
from app.domain import season as season_plan
from app.domain import verdict as run_verdict
from app.garmin.client import BearerToken, GarminFailureStage, GarminPersonalApiError, PersonalApiClient, SyncStopped, key_fingerprint
from app.garmin.sync import default_lookback, empty_pull, mark_interrupted, pull_window
from app.garmin.map import ACTIVITY_MAPPING_VERSION, WEATHER_VERSION, vo2_from_activities
from app.services.secrets import load_garmin_api_key, secret_status
from app.services.runtime import auth_required, deployed
from app.services import coach, digest, media, meals, push, transcribe
from app.services.plan_requests import explicit_constraints, apply_constraints
from app.services.views import (
    activities_view,
    activity_view,
    fitness_view,
    load_view,
    meta,
    notes_view,
    plan_view,
    current_preferences,
    asked_miles,
    active_season,
    season_inputs,
    recovery_view,
    settings_view,
    today_view,
    weather_view,
)
from app.store.firestore import FirestoreStore
from app.store.conversations import ConversationStore, ConversationConflict
from app.store.profiles import ProfileStore, ProfileExists, ProfileInvalid
from app.store.memory import JsonStore, demo_store, file_live_store, stamp

log = logging.getLogger("traininglab")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
# HTTP client INFO/DEBUG output includes private request paths and weather
# coordinates. Keep it out of application logs, including during failed syncs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
# Access logs include activity IDs and query parameters. Application logs keep
# status-only diagnostics instead of recording private request targets.
logging.getLogger("uvicorn.access").disabled = True


class NoteIn(BaseModel):
    mediaIds: list[Annotated[str, Field(min_length=32, max_length=36)]] = Field(default_factory=list, max_length=10)
    title: str = Field(min_length=1, max_length=140)
    body: str = Field(min_length=1, max_length=8000)
    date: str | None = None


class NotePatch(BaseModel):
    starred: bool | None = None
    body: str | None = None
    deleted: bool | None = None


class MealAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mediaIds: list[Annotated[str, Field(min_length=32, max_length=36)]] = Field(default_factory=list, max_length=3)
    caption: str = Field(default="", max_length=4000)


class HealthLogIn(BaseModel):
    intakeCompleteDate: date | None = None
    intakeComplete: bool = False
    requestId: str | None = Field(default=None, pattern=r"^[0-9a-fA-F-]{36}$")
    mediaIds: list[Annotated[str, Field(min_length=32, max_length=36)]] = Field(default_factory=list, max_length=10)
    model_config = ConfigDict(extra="forbid")
    kind: str
    title: str = Field(min_length=1, max_length=140)
    occurredAt: datetime
    notes: str = Field(default="", max_length=4000)
    calories: int | None = Field(default=None, ge=0, le=10000)
    proteinG: float | None = Field(default=None, ge=0, le=1000)
    carbsG: float | None = Field(default=None, ge=0, le=2000)
    fatG: float | None = Field(default=None, ge=0, le=1000)
    hydrationMl: int | None = Field(default=None, ge=0, le=20000)
    recoveryScore: int | None = Field(default=None, ge=1, le=100)
    soreness: int | None = Field(default=None, ge=1, le=5)
    mood: int | None = Field(default=None, ge=1, le=5)
    nutritionEstimate: meals.MealEstimate | None = None
    nutritionSource: Literal["manual", "photo-estimate-reviewed", "text-estimate-reviewed"] = "manual"
    favorite: bool = False
    activityId: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9._:-]+$")

    @field_validator("kind")
    @classmethod
    def health_kind(cls, value: str) -> str:
        if value not in {"meal", "fueling", "hydration", "recovery-checkin", "weekly-review"}:
            raise ValueError("Unsupported health log kind.")
        return value


class ReviewAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=40)


class PlanIn(PlanPreferences):
    conversationVersion: int | None = Field(default=None, ge=0)
    weekOffset: int = Field(default=0, ge=0, le=1)


class EffortIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # True: it was a hard session. False: it was easy. None: forget my call and let Coach read it again.
    hard: bool | None = Field(strict=True)


class CoachTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=2000, strict=True)


class CoachIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=coach.MAX_QUESTION_CHARS, strict=True)
    action: Literal["chat", "load"] = "chat"
    sessionVersion: int | None = Field(default=None, ge=0)
    requestId: str | None = Field(default=None, pattern=r"^[0-9a-fA-F-]{36}$")
    # None lets Coach pick this week or next week from what the athlete said.
    weekOffset: int | None = Field(default=None, ge=0, le=1)
    proposePlan: bool = Field(default=False, strict=True)
    draftPreferences: PlanPreferences | None = None
    history: list[CoachTurn] = Field(default_factory=list, max_length=4)

    @field_validator("question")
    @classmethod
    def nonempty_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A question is required.")
        return value.strip()


def build_store():
    mode = os.getenv("DATA_MODE", "demo").strip().lower()
    if mode != "live":
        # Someone trying the app should see training up to today, not up to when the sample was made.
        return demo_store(last_day=date.today())
    project = os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GCP_PROJECT") or ""
    if deployed() and (not project or os.getenv("STORE", "firestore").strip().lower() != "firestore"):
        raise RuntimeError("Cloud Run live mode requires a project and Firestore storage.")
    if project and os.getenv("STORE", "firestore").strip().lower() == "firestore":
        return FirestoreStore(project)
    return file_live_store()


def create_app(store=None, media_store=None) -> FastAPI:
    app = FastAPI(title="Training Lab", version="2.0.0")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path in {"/api/plan", "/api/settings"}:
            # Do not echo private notes or non-JSON numeric inputs (NaN/Inf).
            # FastAPI's default echo cannot serialize those numeric errors.
            errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
            return JSONResponse(status_code=422, content={"detail": errors})
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(media.MediaError)
    async def media_error(request: Request, exc: media.MediaError):
        return JSONResponse(status_code=exc.status, content={"detail": exc.message})

    origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    extra = os.getenv("CORS_ORIGINS", "")
    origins.extend([item.strip() for item in extra.split(",") if item.strip()])
    app.state.origins = origins
    app.state.store = store or build_store()
    app.state.profiles = ProfileStore(app.state.store)
    app.state.sync_lock = threading.Lock()
    app.state.media_store = media_store or media.build_media_store()
    app.state.media_upload_slots = threading.BoundedSemaphore(2)

    @app.middleware("http")
    async def protect_api(request: Request, call_next):
        # Run before request-body validation and guard every API route, including
        # new routes. Liveness returns only a constant and never reads the store.
        try:
            if request.url.path.startswith("/api/") and request.url.path != "/api/health" and request.method != "OPTIONS":
                await run_in_threadpool(_guard, request)
            response = await call_next(request)
        except HTTPException as exc:
            response = JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        except Exception as exc:
            # Library/storage exceptions can embed tokens or health records.
            # Never send their messages or tracebacks to the client or logs.
            log.error("API request failed (%s).", type(exc).__name__)
            response = JSONResponse(status_code=503, content={"detail": "The service is not ready."})
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, private"
            response.headers["Pragma"] = "no-cache"
            authorization_vary = "Authorization, X-Forwarded-Authorization" if os.getenv("AUTH_PROXY", "").strip().lower() == "gcp-api-gateway" else "Authorization"
            response.headers["Vary"] = ", ".join(filter(None, [response.headers.get("Vary"), authorization_vary]))
        return response

    # CORS must wrap authentication so rejected cross-origin browser requests
    # still expose their 401/403 status to the signed-in frontend.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # Training history compresses to a fraction of its size on a phone connection.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/session")
    def get_session(request: Request):
        # The middleware verifies revocation, provider and allowlist first.
        # Restore client snapshots without loading the full training history.
        remember_owner(request.state.media_owner)
        return {"authorized": True}

    def extra(key: str) -> dict | None:
        return app.state.store.read_extra(key)

    def remember_owner(owner: str) -> None:
        """Note which signed-in athlete this lab belongs to, so the scheduled
        jobs (which have no sign-in) can find the profile. Never breaks sign-in."""
        if getattr(app.state, "owner_uid", None) == owner:
            return
        try:
            if (extra("owner") or {}).get("uid") != owner:
                app.state.store.write_extra("owner", {"uid": owner, "setAt": stamp()})
            app.state.owner_uid = owner
        except Exception as exc:
            log.info("Owner pointer not saved: %s", type(exc).__name__)

    def attachments():
        if app.state.media_store is None:
            raise media.MediaError(503, media.UNAVAILABLE)
        return app.state.media_store

    def validate_media_ids(request, ids):
        if ids:
            normalized = [media.normalized_id(ident) for ident in ids]
            if len(set(normalized)) != len(normalized):
                raise media.MediaError(400, "Attachment IDs must be unique.")
            attachments().validate_ids(request.state.media_owner, normalized)
            return normalized
        return []

    @app.get("/api/media")
    def get_media(request: Request, context: str | None = None, cursor: str | None = None, limit: int = Query(default=50, ge=1, le=50)):
        if context is not None and context not in media.CONTEXTS:
            raise media.MediaError(400, "Invalid attachment context.")
        if cursor:
            cursor = media.normalized_id(cursor)
        return attachments().list(request.state.media_owner, context, cursor, limit)

    @app.put("/api/media/{media_id}")
    async def put_media(media_id: str, request: Request, context: str = "thought", duration_seconds: float | None = None):
        store = attachments()
        media.normalized_id(media_id)
        if context not in media.CONTEXTS:
            raise media.MediaError(400, "Invalid attachment context.")
        mime = media.content_type(request.headers.get("content-type", ""))
        if mime not in media.AUDIO_TYPES | media.PHOTO_TYPES:
            raise media.MediaError(415, "Use JPEG, PNG, WebP, or a supported audio recording.")
        cap = media.MAX_PHOTO_BYTES if mime in media.PHOTO_TYPES else media.MAX_AUDIO_BYTES
        length = request.headers.get("content-length")
        if length is not None:
            try:
                if int(length) < 0 or int(length) > cap:
                    raise media.MediaError(413, "The attachment exceeds the upload size limit.")
            except ValueError:
                raise media.MediaError(400, "Invalid upload length.") from None
        if not app.state.media_upload_slots.acquire(blocking=False):
            raise media.MediaError(429, "Two attachments are already saving. Please retry shortly.")
        try:
            body = bytearray()
            try:
                async with asyncio.timeout(60):
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > cap:
                            raise media.MediaError(413, "The attachment exceeds the upload size limit.")
                        body.extend(chunk)
            except TimeoutError:
                raise media.MediaError(408, "Upload timed out. Your local draft can be retried.") from None
            return await run_in_threadpool(store.upload, request.state.media_owner, media_id, bytes(body), mime, context, duration_seconds)
        finally:
            app.state.media_upload_slots.release()

    @app.get("/api/media/{media_id}/content")
    def get_media_content(media_id: str, request: Request):
        item, data = attachments().get(request.state.media_owner, media_id)
        extension = {"image/jpeg": "jpg", "audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "ogg", "audio/wav": "wav"}[item["contentType"]]
        return Response(content=data, media_type=item["contentType"], headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="attachment.{extension}"',
            "Content-Security-Policy": "default-src 'none'; sandbox",
        })

    @app.delete("/api/media/{media_id}")
    def delete_media(media_id: str, request: Request):
        attachments().delete(request.state.media_owner, media_id)
        return {"deleted": True}

    @app.post("/api/meal-analysis")
    async def post_meal_analysis(body: MealAnalysisIn, request: Request):
        if not body.mediaIds and not body.caption.strip():
            raise HTTPException(status_code=422, detail="Describe a meal or select a photo.")
        if not coach.enabled():
            raise HTTPException(status_code=503, detail="Meal analysis is unavailable. You can still save photos or manual details.")
        photos = await run_in_threadpool(meals.selected_photos, attachments(), request.state.media_owner, body.mediaIds)
        try:
            return await meals.analyze(photos, body.caption)
        except coach.CoachUnavailable:
            raise HTTPException(status_code=503, detail="Could not estimate this meal. Your photos and draft are safe; retry or enter details manually.") from None

    @app.post("/api/coach/transcribe")
    async def post_coach_transcribe(request: Request, duration_seconds: float | None = None):
        """Turn one voice message into text. The audio is never stored."""
        if not transcribe.enabled() or not coach.enabled():
            raise HTTPException(status_code=503, detail="Voice messages are not switched on. Type your message instead.")
        mime = media.content_type(request.headers.get("content-type", ""))
        if mime not in media.AUDIO_TYPES:
            raise media.MediaError(415, "Use a supported audio recording.")
        if not app.state.media_upload_slots.acquire(blocking=False):
            raise media.MediaError(429, "Another recording is still uploading. Please retry shortly.")
        try:
            body = bytearray()
            try:
                async with asyncio.timeout(60):
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > media.MAX_AUDIO_BYTES:
                            raise media.MediaError(413, "The recording is too long. Keep voice messages under five minutes.")
                        body.extend(chunk)
            except TimeoutError:
                raise media.MediaError(408, "Upload timed out. Your recording is still on this device; try again.") from None
            data, mime, _ = media.validate(bytes(body), mime, duration_seconds)
            try:
                text = await transcribe.transcribe(data, mime)
            except transcribe.NoSpeech:
                raise HTTPException(status_code=422, detail="No speech was heard in that recording. Try again a little closer to the microphone.") from None
            except transcribe.TranscriptionUnavailable:
                raise HTTPException(status_code=503, detail="Could not transcribe that recording. It is still on this device; try again.") from None
            return {"text": text}
        finally:
            app.state.media_upload_slots.release()

    def live_session(request: Request, conversations: ConversationStore, session: dict) -> dict:
        """Rebuild a saved proposal against today so the card never shows a past week."""
        reply = session.get("reply") or {}
        preferences, proposal = reply.get("preferences"), reply.get("proposal")
        if not preferences or not isinstance(proposal, dict) or not proposal.get("weekStart"):
            return session
        try:
            snapshot = _snap(app, request)
            today = date.fromisoformat(snapshot.as_of)
            offset = (date.fromisoformat(proposal["weekStart"]) - (today - timedelta(days=today.weekday()))).days // 7
            accepted, carried = bool(session.get("accepted")), False
            if offset < 0 and accepted:
                # That week is over and already saved. Show the live plan instead of an old card.
                updated = {**session, "weekOffset": 0, "reply": {k: v for k, v in reply.items() if k not in {"proposal", "preferences"}}}
            else:
                if offset < 0:
                    offset, carried = 0, True
                offset = min(offset, 1)
                fresh = _proposal(snapshot, {} if accepted else PlanPreferences.model_validate(preferences).model_dump(), offset)
                if carried:
                    fresh["carriedOver"] = True
                updated = {**session, "weekOffset": offset, "reply": {**reply, "proposal": fresh, "preferences": fresh["preferences"] if accepted else preferences}}
            if updated.get("weekOffset") == session.get("weekOffset", 0) and "proposal" in updated["reply"] and not carried:
                return updated
            record = {k: v for k, v in updated.items() if k != "version"}
            return conversations.save(request.state.media_owner, session["version"], record)
        except (HTTPException, ValidationError, ValueError, ConversationConflict):
            return session

    @app.post("/api/coach")
    async def post_coach(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > coach.MAX_REQUEST_BYTES:
                raise HTTPException(status_code=413, detail="Coach request is too large.")
        try:
            request_data = CoachIn.model_validate_json(body)
            question = request_data.question
        except ValidationError:
            raise HTTPException(status_code=400, detail=f"Enter a message of 1 to {coach.MAX_QUESTION_CHARS} characters.") from None
        try:
            conversations = ConversationStore(app.state.profiles)
            session = await run_in_threadpool(conversations.read, request.state.media_owner) if request_data.sessionVersion is not None or request_data.action == "load" else {"version":0,"turns":[]}
            if request_data.action == "load":
                return {"session": await run_in_threadpool(live_session, request, conversations, session)}
            if request_data.requestId and session.get("requestId") == request_data.requestId:
                return {**session["reply"], "session":session}
            if request_data.sessionVersion is not None and session["version"] != request_data.sessionVersion:
                raise HTTPException(status_code=409, detail="Conversation changed in another tab. Reload the conversation before continuing.")
            if not coach.enabled():
                raise HTTPException(status_code=503, detail="Coach is not enabled.")
            origin = coach.service_origin()
            snapshot = await run_in_threadpool(_snap, app, request)
            context = coach.build_context(snapshot)
            context["requestClock"] = snapshot.request_clock
            if getattr(snapshot, "vo2_source", None) == "estimate":
                context["vo2Note"] = "vo2 values are this app's own estimate from pace and heart rate, not Garmin's reading. Say so if you cite them."
            context["dateInstruction"] = "Interpret today, tomorrow and weekdays using requestClock, not UTC. Forecast times remain in the labeled training-location timezone."
            if request_data.history:
                context["conversation"] = [turn.model_dump() for turn in request_data.history]
            if session.get("turns"):
                # Saved turns hold the full reply for display; Coach gets a bounded copy.
                context["conversation"] = [{"role": turn["role"], "text": turn["text"][:2000]} for turn in session["turns"][-8:]]
            today = date.fromisoformat(snapshot.as_of)
            proposal_base = current_preferences(snapshot, today)
            season = active_season(snapshot, today)
            if season:
                context["seasonPlan"] = {
                    "raceDate": season["raceDate"], "summary": season["summary"],
                    "weeks": [{key: week[key] for key in ("weekStart", "phase", "miles", "longRunMiles", "downWeek", "workout")} for week in season["weeks"]],
                }
            if session.get("reply", {}).get("preferences"):
                proposal_base = session["reply"]["preferences"]
            context["planPreferences"] = {k:v for k,v in proposal_base.items() if k not in {"note", "weekMiles"}}
            constraints = explicit_constraints(question, snapshot.request_clock)
            week_offset = constraints.get("weekOffset", request_data.weekOffset)
            if week_offset is not None:
                context["requestedWeekOffset"] = week_offset
            context["explicitRequestedConstraints"] = constraints
            # Coach may answer with a schedule proposal whenever the athlete
            # describes what they want from the week. Nothing saves until accepted.
            context["planProposalAllowed"] = True
            if request_data.proposePlan:
                context["planProposalRequested"] = True
            if request_data.draftPreferences is not None:
                proposal_base = {**current_preferences(snapshot, today), **request_data.draftPreferences.model_dump(exclude={"note"})}
                context["planPreferences"] = request_data.draftPreferences.model_dump(exclude={"note", "weekMiles"})
                context["preferencesAreUnsavedDraft"] = True
            result = await coach.ask(question, context, origin)
            reply = coach.interpret_reply(result["answer"], proposal_base)
            if reply["preferences"] is None and (reply["rejected"] or coach.claims_change(reply["answer"])):
                # Coach said it changed the week but sent no plan the app can show. Ask once more.
                retry_context = {**context, "planProposalRequested": True, "previousReply": reply["answer"][:2000],
                                 "previousReplyProblem": (f"Your preferences were rejected by the planner: {reply['problem']}. Fix them."
                                                          if reply["rejected"] else
                                                          "Your answer described changes to the week but preferences was null. Return the changes in preferences.")}
                try:
                    second = await coach.ask(question, retry_context, origin)
                    second_reply = coach.interpret_reply(second["answer"], proposal_base)
                    if second_reply["preferences"] is not None:
                        result, reply = second, second_reply
                except coach.CoachUnavailable:
                    pass
            if reply["preferences"] is not None:
                if week_offset is None:
                    week_offset = reply["weekOffset"] or 0
                proposed = apply_constraints(reply["preferences"], constraints)
                if season and "mileageMiles" not in reply.get("changed", []) and "mileageMiles" not in constraints:
                    # Coach did not ask for a total, so the proposal keeps whatever applies to its own week:
                    # the same unsaved draft's total, or else the total already saved for that week.
                    same_draft = bool(session.get("reply", {}).get("preferences")) and not session.get("accepted") and session.get("weekOffset", 0) == week_offset
                    if not same_draft and request_data.draftPreferences is None:
                        proposed["mileageMiles"] = asked_miles(snapshot, season_plan.monday_of(today) + timedelta(weeks=week_offset))
                try:
                    preferences = PlanPreferences.model_validate(proposed).model_dump()
                except ValidationError:
                    raise HTTPException(status_code=409, detail="The requested distances conflict with the weekly target or available days. Discuss the conflict before saving.") from None
                result = {"answer": reply["answer"], "model": result["model"], "proposal": _proposal(snapshot, preferences, week_offset), "preferences": preferences}
            else:
                result = {"answer": reply["answer"], "model": result["model"]}
                if reply["rejected"]:
                    result["proposalRejected"] = True
            if week_offset is None:
                week_offset = session.get("weekOffset", 0)
            if request_data.sessionVersion is not None:
                turns=(session.get("turns",[])+[{"role":"user","text":question},{"role":"assistant","text":result["answer"][:8000]}])[-8:]
                draft_reply = result if result.get("proposal") else {**session.get("reply",{}), **result}
                revisions = session.get("revisions", [])
                if result.get("proposal"):
                    revisions = (revisions + [{"createdAt": stamp(), "draftVersion": session["version"]+1, "weekOffset": week_offset, "constraints": constraints, "preferences": preferences}])[-8:]
                try:
                    saved = await run_in_threadpool(conversations.save, request.state.media_owner, session["version"], {"turns":turns,"reply":draft_reply,"revisions":revisions,"requestId":request_data.requestId,"weekOffset":week_offset,"acceptances":session.get("acceptances",[]),"accepted":bool(session.get("accepted")) and not bool(result.get("proposal"))})
                except ConversationConflict:
                    raise HTTPException(status_code=409, detail="Conversation changed in another tab. Your saved plan is unchanged.") from None
                result = {**draft_reply,"session":saved}
            return result
        except coach.CoachUnavailable:
            raise HTTPException(status_code=503, detail="Coach is unavailable. Try again later.") from None

    @app.get("/api/meta")
    def get_meta(request: Request):
        return meta(_snap(app, request))

    @app.get("/api/today")
    def get_today(request: Request):
        remember_owner(request.state.media_owner)
        payload = today_view(_snap(app, request))
        brief = extra("brief")
        # Only this morning's brief. Yesterday's is never shown as today's.
        payload["brief"] = ({key: brief.get(key) for key in ("date", "headline", "body", "call", "createdAt", "sleepIncluded")}
                            if brief and brief.get("date") == payload["date"] else None)
        return payload

    @app.get("/api/weather")
    def get_weather(request: Request):
        return weather_view(_snap(app, request))

    @app.get("/api/activities")
    def get_activities(request: Request, sport: str | None = None):
        return activities_view(_snap(app, request), sport)

    @app.get("/api/activities/{activity_id}")
    def get_activity(activity_id: str, request: Request):
        payload = activity_view(_snap(app, request), activity_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="Activity not in the cache.")
        return payload

    @app.get("/api/photos/{photo_id}")
    def get_area_photo(photo_id: str, small: bool = False):
        # A landscape, but it shows where the athlete trains, so it sits behind sign-in like the rest.
        path = photo_file(photo_id, small)
        if path is None:
            raise HTTPException(status_code=404, detail="No such photo.")
        return Response(content=path.read_bytes(), media_type="image/webp", headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/load")
    def get_load(request: Request, days: int = 112):
        days = max(28, min(days, 400))
        return load_view(_snap(app, request), days)

    @app.get("/api/fitness")
    def get_fitness(request: Request):
        return fitness_view(_snap(app, request))

    @app.get("/api/recovery")
    def get_recovery(request: Request, days: int = 56):
        days = max(14, min(days, 180))
        return recovery_view(_snap(app, request), days)

    @app.get("/api/plan")
    def get_plan(request: Request, week_offset: int = Query(default=0, ge=0, le=1)):
        return plan_view(_snap(app, request), week_offset=week_offset)

    def file_plan(before, preferences: dict, week_offset: int) -> None:
        # With a season plan, a weekly total is an ask for the week being saved and nothing else:
        # it is filed under that week, and other weeks' asks are left exactly as they were.
        today = date.fromisoformat(before.as_of)
        this_monday = season_plan.monday_of(today)
        asks = {week: total for week, total in (before.plan_preferences.get("weekMiles") or {}).items() if week >= this_monday.isoformat()}
        to_save = {**preferences, "weekMiles": asks}
        if active_season(before, today) is not None:
            target = (this_monday + timedelta(weeks=week_offset)).isoformat()
            if to_save.get("mileageMiles") is None:
                asks.pop(target, None)
            else:
                asks[target] = to_save["mileageMiles"]
            to_save["mileageMiles"] = None
        app.state.store.update_plan_preferences(to_save)

    @app.post("/api/plan")
    def post_plan(body: PlanIn, request: Request):
        preferences=body.model_dump(exclude={"conversationVersion","weekOffset"})
        # The schedule editor has no one-off dated runs or rides. Saving from it must
        # not erase the ones Coach set; keep those from this week onward.
        # The editor has no ride days either, so saved weekly rides carry over too.
        for key in ("datedRunMiles", "datedRides", "rideDays"):
            if key in body.model_fields_set:
                continue
            current = _snap(app, request)
            today = date.fromisoformat(current.as_of)
            monday = (today - timedelta(days=today.weekday())).isoformat()
            saved = current.plan_preferences.get(key) or {}
            kept = dict(saved) if key == "rideDays" else {day: value for day, value in saved.items() if day >= monday}
            if key == "rideDays":
                kept = {day: value for day, value in kept.items() if day not in preferences.get("fullRestDays", [])}
            try:
                preferences = PlanPreferences.model_validate({**preferences, key: kept}).model_dump()
            except ValidationError:
                pass
        conversations=ConversationStore(app.state.profiles)
        session=conversations.read(request.state.media_owner) if body.conversationVersion is not None else None
        if session is not None:
            if session["version"]!=body.conversationVersion or not _same_preferences(session.get("reply",{}).get("preferences"), preferences) or session.get("weekOffset",0)!=body.weekOffset:
                raise HTTPException(status_code=409,detail="The conversation draft changed. Review the latest proposal before accepting.")
            if session.get("reply",{}).get("proposal",{}).get("requestConflict"):
                raise HTTPException(status_code=409,detail="Resolve the requested-versus-proposed distance conflict with Coach before saving.")
        file_plan(_snap(app, request), preferences, body.weekOffset)
        saved_plan=plan_view(_snap(app, request), week_offset=body.weekOffset)
        if session is not None:
            receipt={"acceptedAt":stamp(),"draftVersion":session["version"],"weekOffset":body.weekOffset,"preferences":preferences}
            try:
                conversations.save(request.state.media_owner,session["version"],{**session,"reply":{**session.get("reply",{}),"proposal":saved_plan,"preferences":preferences},"accepted":True,"acceptances":(session.get("acceptances",[])+[receipt])[-20:]})
            except ConversationConflict:
                raise HTTPException(status_code=409,detail="Preferences were saved, but the conversation changed before the receipt was attached. Check Weekly schedule before retrying.") from None
        return saved_plan

    @app.post("/api/runs/read")
    async def post_runs_read(request: Request):
        """Have Coach say what each unread recent run was, and save it on the run."""
        snapshot = await run_in_threadpool(_snap, app, request)
        today = date.fromisoformat(snapshot.as_of)
        waiting = run_verdict.pending(snapshot.activities, today)
        if not waiting:
            return {"read": 0, "remaining": 0}
        if not coach.enabled():
            raise HTTPException(status_code=503, detail="Coach is not enabled.")
        if getattr(app.state, "runs_busy", False):
            raise HTTPException(status_code=409, detail="Coach is already reading your runs.")
        app.state.runs_busy = True
        try:
            origin = coach.service_origin()
            inputs = await run_in_threadpool(season_inputs, snapshot)
            paces, recent = (inputs["paces"], inputs["recentRunning"]) if inputs else ({}, {})
            wanted = {str(row["id"]) for row in waiting}
            context = coach.build_runs_context(run_verdict.with_same_day(waiting, snapshot.activities), wanted, paces, recent, today)
            reply = await coach.ask_runs(context, origin)
            saved = 0
            for item in reply.runs:
                # Only runs that were asked about are ever written, once each.
                if item.id in wanted:
                    wanted.discard(item.id)
                    original = next(row for row in waiting if str(row["id"]) == item.id)
                    current_snapshot = await run_in_threadpool(_snap, app, request)
                    current = next((row for row in current_snapshot.activities if str(row.get("id")) == item.id), None)
                    # A correction or new detail arriving during the model call
                    # invalidates this answer; never knowingly overwrite it.
                    if current is None or (current.get("verdict") or {}).get("source") == "you" or run_verdict.evidence_key(current) != run_verdict.evidence_key(original):
                        continue
                    if await run_in_threadpool(app.state.store.update_activity, item.id, {"verdict": run_verdict.stamped(item, stamp(), current)}):
                        saved += 1
            fresh = await run_in_threadpool(_snap, app, request)
            return {"read": saved, "remaining": len(run_verdict.pending(fresh.activities, today, limit=200))}
        except coach.CoachUnavailable:
            raise HTTPException(status_code=503, detail="Coach could not read your runs just now. They will be read after the next refresh.") from None
        finally:
            app.state.runs_busy = False

    @app.put("/api/activities/{activity_id}/effort")
    def put_activity_effort(activity_id: str, body: EffortIn, request: Request):
        """The athlete's own call on a run. It wins over Coach's read and survives every sync."""
        snapshot = _snap(app, request)
        activity = next((item for item in snapshot.activities if str(item.get("id")) == activity_id), None)
        if activity is None or activity.get("sport") != "running":
            raise HTTPException(status_code=404, detail="That run is not on file.")
        change = None if body.hard is None else run_verdict.overruled(activity, body.hard, stamp())
        if not app.state.store.update_activity(activity_id, {"verdict": change}):
            raise HTTPException(status_code=404, detail="That run is not on file.")
        payload = activity_view(_snap(app, request), activity_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="That run is not on file.")
        return payload

    @app.post("/api/season")
    async def post_season(request: Request):
        """Have Coach write the road to race day, apply the step-up limits, and save it."""
        if not coach.enabled():
            raise HTTPException(status_code=503, detail="Coach is not enabled.")
        if getattr(app.state, "season_busy", False):
            raise HTTPException(status_code=409, detail="Coach is already writing your season plan.")
        app.state.season_busy = True
        try:
            origin = coach.service_origin()
            snapshot = await run_in_threadpool(_snap, app, request)
            inputs = await run_in_threadpool(season_inputs, snapshot)
            if inputs is None:
                raise HTTPException(status_code=409, detail="Add a running race with a future date in Settings first.")
            draft = await coach.ask_season(coach.build_season_context(inputs), origin)
            try:
                record = season_plan.build_record(draft=draft, mondays=inputs["mondays"], basis=inputs["basis"],
                                                  race=inputs["race"], as_of=inputs["asOf"], created_at=stamp(), course=inputs["course"])
            except ValueError:
                raise coach.CoachUnavailable() from None
            await run_in_threadpool(app.state.store.update_season, record)
            return plan_view(await run_in_threadpool(_snap, app, request))
        except coach.CoachUnavailable:
            raise HTTPException(status_code=503, detail="Coach could not write the season plan. Try again in a minute.") from None
        finally:
            app.state.season_busy = False

    # ── Weekly review: read it, and accept its proposal with one tap ──────
    def review_view(snapshot) -> dict | None:
        record = extra("review")
        if not record:
            return None
        try:
            reviewed = date.fromisoformat(record["weekStart"])
        except (KeyError, TypeError, ValueError):
            return None
        monday = season_plan.monday_of(date.fromisoformat(snapshot.as_of))
        # 1 on the Sunday it is written (the proposal is for next week), 0 through the week after.
        offset = (reviewed + timedelta(weeks=1) - monday).days // 7
        if offset not in (0, 1):
            return None
        proposal = None
        if record.get("preferences") and not record.get("accepted"):
            try:
                proposal = _proposal(snapshot, PlanPreferences.model_validate(record["preferences"]).model_dump(), offset)
            except ValidationError:
                proposal = None
        return {**{key: record.get(key) for key in ("id", "weekStart", "grade", "summary", "next", "createdAt", "acceptedAt")},
                "accepted": bool(record.get("accepted")), "weekOffset": offset, "proposal": proposal}

    @app.get("/api/review")
    def get_review(request: Request):
        return {"review": review_view(_snap(app, request))}

    @app.post("/api/review/accept")
    def post_review_accept(body: ReviewAccept, request: Request):
        record = extra("review")
        if not record or record.get("id") != body.id:
            raise HTTPException(status_code=409, detail="This review was replaced by a newer one. Reload to see it.")
        snapshot = _snap(app, request)
        view = review_view(snapshot)
        if view is None:
            raise HTTPException(status_code=409, detail="That week has passed. Ask Coach for a fresh plan.")
        if not record.get("accepted"):
            if view["proposal"] is None:
                raise HTTPException(status_code=409, detail="This review has no plan change to save.")
            if view["proposal"].get("requestConflict"):
                raise HTTPException(status_code=409, detail="This plan no longer fits the week as it stands. Talk it through with Coach.")
            # Saved from the server's own copy: the phone only names the review.
            file_plan(snapshot, PlanPreferences.model_validate(record["preferences"]).model_dump(), view["weekOffset"])
            app.state.store.write_extra("review", {**record, "accepted": True, "acceptedAt": stamp()})
            snapshot = _snap(app, request)
            view = review_view(snapshot)
        return {"review": view, "plan": plan_view(snapshot, week_offset=view["weekOffset"])}

    # ── Notifications ─────────────────────────────────────────────────────
    def devices() -> list[dict]:
        return list((extra("push") or {}).get("subscriptions") or [])

    def notify(title: str, body: str, url: str) -> int:
        """Send to every subscribed device and forget the ones that are gone. Never raises."""
        try:
            subscribed = devices()
            sent, gone = push.send(subscribed, {"title": title[:80], "body": coach._clip(body, 170), "url": url})
            if gone:
                app.state.store.write_extra("push", {"subscriptions": [row for row in subscribed if row.get("endpoint") not in gone]})
            return sent
        except Exception as exc:
            log.info("Notification not sent: %s", type(exc).__name__)
            return 0

    @app.get("/api/push")
    def get_push():
        ready = push.configured()
        return {"available": ready, "publicKey": push.public_key() if ready else None, "devices": len(devices())}

    @app.post("/api/push/subscribe")
    def post_push_subscribe(body: push.Subscription, request: Request):
        if not push.configured():
            raise HTTPException(status_code=503, detail="Notifications are not set up on the server.")
        if not push.valid_endpoint(body.endpoint):
            raise HTTPException(status_code=400, detail="This browser's notification service is not supported.")
        remember_owner(request.state.media_owner)
        kept = [row for row in devices() if row.get("endpoint") != body.endpoint]
        kept.append({"endpoint": body.endpoint, "keys": body.keys.model_dump(), "createdAt": stamp()})
        kept = kept[-push.MAX_DEVICES:]
        app.state.store.write_extra("push", {"subscriptions": kept})
        return {"ok": True, "devices": len(kept)}

    @app.post("/api/push/unsubscribe")
    def post_push_unsubscribe(body: push.Endpoint):
        kept = [row for row in devices() if row.get("endpoint") != body.endpoint]
        app.state.store.write_extra("push", {"subscriptions": kept})
        return {"ok": True, "devices": len(kept)}

    @app.post("/api/push/test")
    def post_push_test():
        if not push.configured():
            raise HTTPException(status_code=503, detail="Notifications are not set up on the server.")
        return {"sent": notify("Training Lab", "Notifications are on. Your morning brief will arrive here.", "/")}

    # ── Scheduled Coach jobs: the morning brief and the Sunday review ─────
    # Both sit outside /api/ like /internal/sync and admit the scheduler only.
    # These are the only places Coach is called without the athlete asking.
    NO_STORE = {"Cache-Control": "no-store, private"}

    def sync_quietly() -> bool:
        """Pull fresh Garmin data first so the note is about today. A failed or skipped sync never stops the note."""
        if not app.state.sync_lock.acquire(blocking=False):
            return False
        try:
            result = perform_sync(True)
            return not result.get("skipped") and not result.get("sample")
        except Exception as exc:
            log.info("Sync before a scheduled note did not finish: %s", type(exc).__name__)
            return False
        finally:
            app.state.sync_lock.release()

    def job_snapshot():
        owner = (extra("owner") or {}).get("uid")
        return _snap_for(app, owner) if owner else None

    NO_OWNER = "Open the app once so the job knows whose plan to read."

    @app.post("/internal/brief")
    async def scheduled_brief(request: Request):
        _scheduler_guard(request)
        if getattr(app.state, "brief_busy", False):
            return JSONResponse({"skipped": True, "reason": "A brief is already being written."}, headers=NO_STORE)
        app.state.brief_busy = True
        try:
            outcome = {"synced": await run_in_threadpool(sync_quietly)}
            if not coach.enabled():
                return JSONResponse({**outcome, "skipped": True, "reason": "Coach is not enabled."}, headers=NO_STORE)
            snapshot = await run_in_threadpool(job_snapshot)
            if snapshot is None:
                return JSONResponse({**outcome, "skipped": True, "reason": NO_OWNER}, headers=NO_STORE)
            existing = await run_in_threadpool(extra, "brief")
            if existing and existing.get("date") == snapshot.as_of and existing.get("sleepIncluded"):
                return JSONResponse({**outcome, "skipped": True, "reason": "Today's brief is already written."}, headers=NO_STORE)
            plan = await run_in_threadpool(plan_view, snapshot)
            context = digest.brief_context(snapshot, plan)
            reply = await digest.ask_brief(context, coach.service_origin())
            record = {"date": snapshot.as_of, **reply.model_dump(), "createdAt": stamp(),
                      "sleepIncluded": context["brief"]["lastNightSleepReceived"]}
            await run_in_threadpool(app.state.store.write_extra, "brief", record)
            pushed = await run_in_threadpool(notify, record["headline"], record["body"], "/")
            return JSONResponse({**outcome, "written": True, "sleepIncluded": record["sleepIncluded"], "pushed": pushed}, headers=NO_STORE)
        except coach.CoachUnavailable:
            # A failure status lets the scheduler try once more.
            raise HTTPException(status_code=503, detail="Coach could not write the brief.") from None
        finally:
            app.state.brief_busy = False

    @app.post("/internal/review")
    async def scheduled_review(request: Request):
        _scheduler_guard(request)
        if getattr(app.state, "review_busy", False):
            return JSONResponse({"skipped": True, "reason": "A review is already being written."}, headers=NO_STORE)
        app.state.review_busy = True
        try:
            outcome = {"synced": await run_in_threadpool(sync_quietly)}
            if not coach.enabled():
                return JSONResponse({**outcome, "skipped": True, "reason": "Coach is not enabled."}, headers=NO_STORE)
            snapshot = await run_in_threadpool(job_snapshot)
            if snapshot is None:
                return JSONResponse({**outcome, "skipped": True, "reason": NO_OWNER}, headers=NO_STORE)
            today = date.fromisoformat(snapshot.as_of)
            monday = season_plan.monday_of(today)
            existing = await run_in_threadpool(extra, "review")
            if existing and existing.get("weekStart") == monday.isoformat():
                return JSONResponse({**outcome, "skipped": True, "reason": "This week's review is already written."}, headers=NO_STORE)
            plan = await run_in_threadpool(plan_view, snapshot)
            next_plan = await run_in_threadpool(plan_view, snapshot, None, 1)
            base = current_preferences(snapshot, today, 1)
            reply = await digest.ask_review(digest.review_context(snapshot, plan, next_plan, base), coach.service_origin())
            preferences, suggested = None, digest.review_preferences(reply.preferences, base)
            if suggested:
                preferences, changed = suggested
                if active_season(snapshot, today) is not None and "mileageMiles" not in changed:
                    # Coach did not ask for a total, so next week keeps whatever is already filed for it.
                    preferences["mileageMiles"] = asked_miles(snapshot, monday + timedelta(weeks=1))
                # Keep a proposal only if it changes something and the planner can deliver it.
                if _same_preferences(base, preferences) or _proposal(snapshot, preferences, 1)["requestConflict"]:
                    preferences = None
            record = {"id": uuid.uuid4().hex[:12], "weekStart": monday.isoformat(), "grade": reply.grade,
                      "summary": reply.summary, "next": reply.next, "preferences": preferences,
                      "createdAt": stamp(), "accepted": False, "acceptedAt": None}
            await run_in_threadpool(app.state.store.write_extra, "review", record)
            pushed = await run_in_threadpool(notify, "Your week in review", reply.summary, "/plan/")
            return JSONResponse({**outcome, "written": True, "proposal": preferences is not None, "pushed": pushed}, headers=NO_STORE)
        except coach.CoachUnavailable:
            raise HTTPException(status_code=503, detail="Coach could not write the review.") from None
        finally:
            app.state.review_busy = False

    @app.get("/api/settings")
    def get_settings(request: Request):
        return settings_view(_snap(app, request))

    def profile_patch(body: SettingsPatch):
        try:
            return normalized_profile_patch(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @app.put("/api/settings")
    def put_settings(body: SettingsPatch, request: Request):
        try:
            record = app.state.profiles.update(request.state.media_owner, profile_patch(body))
        except ProfileInvalid as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"athlete": record["athlete"]}

    @app.get("/api/profile")
    def get_profile(request: Request):
        record = app.state.profiles.read(request.state.media_owner)
        return {"schemaVersion": 1, "exists": record is not None,
                "athlete": record["athlete"] if record else default_athlete()}

    @app.post("/api/profile/import")
    async def import_profile(request: Request):
        # Stream bound before parsing, with no content or validation values in logs.
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 32768:
                raise HTTPException(status_code=413, detail="Profile import is too large.")
        try:
            body = ProfileImport.model_validate_json(raw)
        except ValidationError:
            raise HTTPException(status_code=400, detail="Choose a valid version 1 profile JSON file with supported fields.") from None
        try:
            record = await run_in_threadpool(app.state.profiles.update, request.state.media_owner, profile_patch(body.athlete), create_only=True)
        except ProfileInvalid as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except ProfileExists:
            raise HTTPException(status_code=409, detail="A profile already exists for this account. Review it in Settings instead of importing over it.") from None
        return {"schemaVersion": 1, "athlete": record["athlete"], "imported": True}

    @app.get("/api/notes")
    def get_notes(request: Request):
        return notes_view(_snap(app, request))

    @app.post("/api/health-log")
    def post_health_log(body: HealthLogIn, request: Request):
        snap = _snap(app, request)
        data = body.model_dump(mode="json")
        data["mediaIds"] = validate_media_ids(request, body.mediaIds)
        if body.intakeCompleteDate:
            if body.kind != "weekly-review":
                raise HTTPException(status_code=422, detail="Intake completeness belongs to a daily review.")
            from app.services.energy import intake_fingerprint, day_meals, number
            reviewed_meals = day_meals(snap, body.intakeCompleteDate.isoformat())
            if body.intakeComplete and (not reviewed_meals or any(number((n.get("data") or {}).get("calories")) is None for n in reviewed_meals)):
                raise HTTPException(status_code=422, detail="Add calories for each meal and drink before marking the day complete.")
            data["intakeFingerprint"] = intake_fingerprint(snap, body.intakeCompleteDate.isoformat())
        if len(json.dumps(data, separators=(",", ":")).encode("utf-8")) > 12000:
            raise HTTPException(status_code=413, detail="Health log is too large.")
        entry = {
            "id": "meal-" + body.requestId if body.requestId else uuid.uuid4().hex[:12],
            "date": data["occurredAt"][:10] or snap.as_of,
            "title": data.pop("title").strip(),
            "body": data.pop("notes").strip(),
            "kind": data.pop("kind"),
            "starred": bool(data.get("favorite")),
            "sample": False,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "deleted": False,
            "data": data,
        }
        if body.requestId:
            import hashlib
            fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
            entry["requestFingerprint"] = fingerprint
            saved = app.state.store.create_note_once(entry)
            if saved.get("requestFingerprint") != fingerprint:
                raise HTTPException(status_code=409, detail="This save ID already belongs to a different meal draft.")
            return saved
        app.state.store.add_note(entry)
        return entry

    @app.post("/api/notes")
    def post_note(body: NoteIn, request: Request):
        snap = _snap(app, request)
        note = {
            "id": uuid.uuid4().hex[:12],
            "date": body.date or snap.as_of,
            "title": body.title.strip(),
            "body": body.body.strip(),
            "kind": "note",
            "mediaIds": validate_media_ids(request, body.mediaIds),
            "starred": False,
            "sample": False,
            "createdAt": stamp(),
        }
        app.state.store.add_note(note)
        return note

    @app.patch("/api/notes/{note_id}")
    def patch_note(note_id: str, body: NotePatch, request: Request):
        updated = app.state.store.update_note(note_id, body.model_dump(exclude_none=True))
        if updated is None:
            raise HTTPException(status_code=404, detail="Note not found.")
        return updated

    @app.post("/api/sync")
    def post_sync(request: Request, force: bool = False):
        if not app.state.sync_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="A sync is already in progress.")
        try:
            return perform_sync(force)
        finally:
            app.state.sync_lock.release()

    @app.post("/internal/sync")
    def scheduled_sync(request: Request):
        # The nightly job's own door. It sits outside /api/ because the job has
        # no athlete sign-in; _scheduler_guard admits one service account only.
        # Never forced: the cooldown and the recent-sync skip both still apply.
        _scheduler_guard(request)
        if not app.state.sync_lock.acquire(blocking=False):
            result = {"skipped": True, "reason": "A sync is already in progress."}
        else:
            try:
                result = perform_sync(False)
            finally:
                app.state.sync_lock.release()
        # Job logs keep the response. Send back the outcome, never health data.
        keep = ("skipped", "reason", "partial", "sample", "live", "lastSyncAt", "finishedAt", "retryAfterAt", "warnings")
        return JSONResponse(content={key: result[key] for key in keep if key in result}, headers={"Cache-Control": "no-store, private"})

    def perform_sync(force: bool):
        store = app.state.store
        if getattr(store, "sample", False):
            return {
                "sample": True,
                "live": False,
                "refreshed": True,
                "message": "Sample refreshed. Live Garmin is not connected.",
            }
        snap = store.snapshot()
        now = datetime.now(timezone.utc)
        if snap.sync.get("retryAfterAt") and datetime.fromisoformat(snap.sync["retryAfterAt"]) > now:
            return {"skipped": True, "reason": "Garmin cooldown is active.", "partial": True, "retryAfterAt": snap.sync["retryAfterAt"], "lastSyncAt": snap.sync.get("finishedAt")}
        cold_start, cold_end = default_lookback(False, now.date())
        upgrade_units = snap.sync.get("activityMappingVersion") != ACTIVITY_MAPPING_VERSION and any(
            row.get("source") == "garmin-personal-api" and row.get("mappingVersion") in {None, 0, 1}
            and cold_start.isoformat() <= row.get("date", "") <= cold_end.isoformat()
            for row in snap.activities
        )
        upgrade_weather = snap.sync.get("weatherMappingVersion") != WEATHER_VERSION and any(
            row.get("source") == "garmin-personal-api" for row in snap.activities
        )
        if snap.sync.get("finishedAt") and not snap.sync.get("partial") and not force and not upgrade_units and not upgrade_weather:
            finished = datetime.fromisoformat(snap.sync["finishedAt"])
            age_hours = (datetime.now(timezone.utc) - finished).total_seconds() / 3600
            if age_hours < 6:
                return {"skipped": True, "reason": "Last sync was under 6 hours ago.", "partial": False, "lastSyncAt": snap.sync["finishedAt"]}
        status = secret_status()
        if not status["secretConfigured"]:
            raise HTTPException(status_code=409, detail="No Garmin key is configured on the server.")
        start, end = default_lookback(bool(snap.activities), now.date())
        resume = snap.sync.get("checkpoint") if snap.sync.get("partial") else None
        if resume and snap.sync.get("window"):
            start = date.fromisoformat(snap.sync["window"]["start"])
            end = date.fromisoformat(snap.sync["window"]["end"])
        if resume and (end < now.date() or (force and resume.get("coreComplete"))):
            # Weather enrichment must not freeze the activity feed at the old
            # snapshot. Restart core reads on a new day or explicit refresh;
            # preserve completed per-activity enrichment and its saved data.
            end = max(end, now.date())
            resume = {
                **resume, "activityOffset": 0, "activitiesDone": False, "coreComplete": False,
                "completed": [task for task in resume.get("completed", [])
                              if task.startswith(("weather-", "activity-splits:", "activity-details:", "activity-recording:"))],
            }
        if upgrade_units and (not resume or resume.get("mappingVersion") != ACTIVITY_MAPPING_VERSION):
            # One explicit bounded refresh repairs old distance/time units from
            # authoritative summaries. Never infer those old values on read.
            if resume and (start, end) == (cold_start, cold_end):
                resume = {**resume, "activityOffset": 0, "activitiesDone": False, "mappingVersion": ACTIVITY_MAPPING_VERSION}
            else:
                resume = None
            start, end = cold_start, cold_end
        if upgrade_weather and (not resume or resume.get("weatherMappingVersion") != WEATHER_VERSION):
            # Re-read existing Garmin summaries once to recover absolute start
            # timestamps. Include the cached historical window, not only the
            # normal recent-sync lookback. The existing budget/resume gates apply.
            known_dates = [date.fromisoformat(row["date"]) for row in snap.activities
                           if row.get("source") == "garmin-personal-api" and row.get("date")]
            start = min([cold_start, *known_dates])
            end = cold_end
            resume = None
        try:
            api_key = load_garmin_api_key()
        except Exception:
            log.warning("Garmin credential could not be loaded.")
            raise HTTPException(status_code=503, detail="The Garmin credential is not available.") from None
        fingerprint = key_fingerprint(api_key)
        client = PersonalApiClient()
        token = None
        try:
            cached = store.read_token() if hasattr(store, "read_token") else None
            if cached and cached.get("fingerprint") == fingerprint and cached.get("accessToken"):
                token = BearerToken(cached["accessToken"], float(cached["expiresAt"]))
                client.use_token(token)
                client._key_for_refresh = api_key
                if not token.fresh():
                    token = client.obtain_token(api_key)
                    store.save_token(token.access_token, token.expires_at, fingerprint)
            else:
                token = client.obtain_token(api_key)
                store.save_token(token.access_token, token.expires_at, fingerprint)
            pulled = pull_window(client, start, end, resume=resume, existing_activities=snap.activities)
            refreshed = client.token()
            if refreshed is not None and refreshed != token:
                store.save_token(refreshed.access_token, refreshed.expires_at, fingerprint)
                token = refreshed
        except SyncStopped as exc:
            pulled = mark_interrupted(empty_pull(start, end, resume), exc)
        except GarminPersonalApiError as exc:
            stage = exc.stage.value if isinstance(exc.stage, GarminFailureStage) else "unknown"
            status = exc.status_code if type(exc.status_code) is int and 100 <= exc.status_code <= 599 else None
            log.info("Garmin sync failed (stage %s, upstream status %s).", stage, status)
            if exc.stage is GarminFailureStage.TOKEN_EXCHANGE and status in {401, 403}:
                detail = "Garmin rejected the configured Personal API key. Check that the existing key is active, has not expired, and was copied correctly."
            elif exc.stage is GarminFailureStage.DATA_READ and status in {401, 403}:
                detail = "Garmin rejected access to its data after authentication. Check the Personal API access status before retrying."
            else:
                detail = "Garmin sync failed. Try again later."
            raise HTTPException(status_code=502, detail=detail) from None
        finally:
            client.close()
            del api_key
        summary = {
            "finishedAt": snap.sync.get("finishedAt") if pulled["partial"] else stamp(),
            # When the training data itself was last read to the end. The extras after it may still be filling in.
            "currentAt": stamp() if pulled["coreRead"] else snap.sync.get("currentAt"),
            "attemptedAt": stamp(),
            "partial": pulled["partial"],
            "warnings": pulled["warnings"],
            "requestCount": client.request_count,
            "retryAfterAt": (datetime.now(timezone.utc) + timedelta(seconds=pulled["retryAfterSeconds"])).isoformat() if pulled["retryAfterSeconds"] else None,
            "progress": pulled.get("progress") or {"completedTasks": len(pulled["checkpoint"]["completed"]), "activityPages": (pulled["checkpoint"]["activityOffset"] + 19) // 20, "coreComplete": bool(pulled["checkpoint"].get("coreComplete"))},
            "activityMappingVersion": ACTIVITY_MAPPING_VERSION if pulled["checkpoint"]["activitiesDone"] else snap.sync.get("activityMappingVersion"),
            "weatherMappingVersion": WEATHER_VERSION if pulled["checkpoint"]["activitiesDone"] else snap.sync.get("weatherMappingVersion"),
            "activities": len(pulled["activities"]),
            "sleepNights": len(pulled["sleep"]),
            "wellnessDays": len(pulled["wellness"]),
            "endpoints": pulled["endpointNotes"],
            "window": {"start": pulled["start"], "end": pulled["end"]},
            "tokenExpiresAt": datetime.fromtimestamp(token.expires_at, tz=timezone.utc).isoformat() if token else snap.sync.get("tokenExpiresAt"),
        }
        store.merge_pull(pulled, {**summary, "checkpoint": pulled["checkpoint"] if pulled["partial"] else None})
        return summary

    return app


from app.services.request_clock import request_clock


def _same_preferences(saved: dict | None, posted: dict) -> bool:
    """Compare a saved draft with what was posted, ignoring server-kept fields and old shapes."""
    def normal(value):
        known = {key: item for key, item in (value or {}).items() if key in PlanPreferences.model_fields}
        return PlanPreferences.model_validate(known).model_dump(exclude={"weekMiles"})
    try:
        return saved is not None and normal(saved) == normal(posted)
    except ValidationError:
        return False


def _proposal(snapshot, preferences: dict, week_offset: int) -> dict:
    """Build the reviewed week for a set of preferences and flag request conflicts."""
    proposal = plan_view(snapshot, preferences, week_offset=week_offset)
    preferences = proposal.get("preferences") or preferences
    requested, actual = preferences.get("mileageMiles"), proposal.get("targetMiles")
    proposal["requestedMiles"] = requested
    proposal["requestConflict"] = bool(proposal.get("workoutConflict") or (requested is not None and actual is not None and abs(actual - requested) > 0.1))
    for day in proposal.get("days", []):
        pinned = (preferences.get("datedRunMiles") or {}).get(day["date"], (preferences.get("runDayMiles") or {}).get(day["weekday"]))
        if pinned is not None and day["relation"] != "past":
            scheduled = sum((row.get("distanceMeters") or 0) / 1609.344 for row in day["sessions"] if row.get("sport") == "running")
            if abs(scheduled - pinned) > 0.1:
                proposal["requestConflict"] = True
    return proposal


def _snap(app: FastAPI, request: Request):
    return _snap_for(app, request.state.media_owner, request.query_params.get("clientTimezone"))


def _snap_for(app: FastAPI, owner: str, device_zone: str | None = None):
    """The training snapshot with one athlete's profile and clock. The scheduled
    jobs call this directly: they have an owner on file but no request."""
    try:
        snap = copy(app.state.store.snapshot())
        profile = app.state.profiles.read(owner)
        if profile:
            snap.athlete = profile["athlete"]
        elif not (snap.sample and owner == "local-development"):
            # No runtime fallback to a global legacy profile for any account.
            snap.athlete = default_athlete()
        clock = request_clock(device_zone, snap.athlete.get("timezone"))
        snap.request_clock = clock
        # Keep synthetic fixture dates stable when no device context is supplied.
        if not snap.sample or device_zone:
            snap.as_of = clock["localDate"]
        snap.athlete = {**snap.athlete, "timezone": clock["timezone"]}
        _fill_vo2(snap)
        return snap
    except Exception as exc:
        log.info("Snapshot failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="The data store is not ready.") from exc


def _fill_vo2(snap) -> None:
    """Use Garmin's VO2 max when it exists; otherwise the app's own estimate, labelled as such."""
    snap.vo2_source, snap.vo2_basis, snap.prediction_source = ("garmin" if snap.vo2 else None), None, ("garmin" if snap.predictions else None)
    if not snap.vo2:
        from_runs = vo2_from_activities(snap.activities)
        if from_runs:
            snap.vo2, snap.vo2_source = from_runs, "garmin"
    if not snap.vo2:
        try:
            as_of = date.fromisoformat(snap.as_of)
        except (TypeError, ValueError):
            return
        result = vo2_estimate.estimate(snap.activities, snap.wellness, snap.athlete.get("currentAge"), as_of)
        snap.vo2_basis = result["basis"]
        if result["series"]:
            snap.vo2, snap.vo2_source = result["series"], "estimate"
    if not snap.predictions and snap.vo2 and snap.vo2_source == "estimate":
        latest = snap.vo2[-1]
        times = vo2_estimate.predictions(latest["value"], latest["date"])
        if times:
            snap.predictions, snap.prediction_source = [times], "estimate"


def _scheduler_guard(request: Request) -> None:
    """Admit the nightly job and nobody else.

    Off unless SCHEDULER_INVOKER names the job's service account, and only on
    Cloud Run. Cloud Run checks the caller's Google token before the request
    gets here (the service is private) and may strip its signature, so this
    reads the already-checked claims. That holds only while the service stays
    private: never grant allUsers the invoker role with this route enabled.
    The gateway cannot use it: it does not route /internal/, and its own
    service account is not the one named here.
    """
    expected = (os.getenv("SCHEDULER_INVOKER") or "").strip().lower()
    if not expected or not deployed():
        raise HTTPException(status_code=404, detail="Not Found")
    header = request.headers.get("authorization") or ""
    parts = header[7:].strip().split(".") if header.lower().startswith("bearer ") else []
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="Sign in required.")
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except Exception:
        raise HTTPException(status_code=401, detail="Sign in required.") from None
    if not isinstance(claims, dict) or claims.get("email_verified") is not True or str(claims.get("email") or "").lower() != expected:
        log.info("Scheduled sync rejected: caller is not the scheduler.")
        raise HTTPException(status_code=403, detail="Not allowed.")


def _guard(request: Request) -> None:
    proxy = os.getenv("AUTH_PROXY", "direct").strip().lower()
    if proxy not in {"direct", "gcp-api-gateway"}:
        raise HTTPException(status_code=503, detail="Authentication is not configured.")
    if not auth_required():
        # Sign-in is off on a laptop, so only the app's own pages on that laptop may ask. Any other
        # page open in the browser could point its name at 127.0.0.1 to read the data, or post to Coach.
        host, page = request.url.hostname or "", request.headers.get("origin")
        if ("." in host and host != "127.0.0.1") or (page and page not in request.app.state.origins):
            raise HTTPException(status_code=403, detail="Without sign-in, open this on the same computer: http://127.0.0.1")
        request.state.media_owner = "local-development"
        return
    allowed = (os.getenv("ALLOWED_EMAIL") or "").strip().lower()
    if not allowed or (deployed() and os.getenv("FIREBASE_AUTH_EMULATOR_HOST")):
        log.error("Authentication is not configured securely.")
        raise HTTPException(status_code=503, detail="Authentication is not configured.")
    header_name = "x-forwarded-authorization" if proxy == "gcp-api-gateway" else "authorization"
    header = request.headers.get(header_name) or ""
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in required.")
    token = header[7:].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required.")
    try:
        import firebase_admin
        from firebase_admin import auth as firebase_auth

        if not firebase_admin._apps:
            firebase_admin.initialize_app()
        decoded = firebase_auth.verify_id_token(token, check_revoked=True)
    except Exception as exc:
        log.info("Auth rejected: %s", type(exc).__name__)
        raise HTTPException(status_code=401, detail="Sign in required.") from exc
    email = (decoded.get("email") or "").lower()
    provider = (decoded.get("firebase") or {}).get("sign_in_provider")
    if decoded.get("email_verified") is not True or provider != "google.com":
        raise HTTPException(status_code=403, detail="A verified Google account is required.")
    if email != allowed:
        raise HTTPException(status_code=403, detail="This lab is locked to one athlete.")
    # Only verified claims set the object namespace, never headers/query input.
    owner = decoded.get("uid") or decoded.get("sub")
    if not isinstance(owner, str) or not owner or len(owner) > 128:
        raise HTTPException(status_code=403, detail="A verified user identity is required.")
    request.state.media_owner = owner


app = create_app()
