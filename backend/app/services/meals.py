"""Explicit photo estimates. No photo URLs, identifiers, prompts or results are logged."""
import asyncio
import base64
import io
import json
import httpx
from PIL import Image
from pydantic import BaseModel, Field, ConfigDict, model_validator
from starlette.concurrency import run_in_threadpool
from app.services import coach, media

class MealEstimate(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    calories: int = Field(ge=0, le=10000)
    caloriesLow: int = Field(ge=0, le=10000)
    caloriesHigh: int = Field(ge=0, le=10000)
    proteinG: float = Field(ge=0, le=1000)
    carbsG: float = Field(ge=0, le=2000)
    fatG: float = Field(ge=0, le=1000)
    explanation: str = Field(max_length=800)

    @model_validator(mode='after')
    def ordered(self):
        if not self.caloriesLow <= self.calories <= self.caloriesHigh:
            raise ValueError('Invalid estimate range')
        return self

def selected_photos(store, owner, ids):
    ids = [media.normalized_id(value) for value in ids]
    if len(ids) != len(set(ids)):
        raise media.MediaError(400, 'Select distinct meal photos.')
    photos = []
    for ident in ids:
        item, data = store.get(owner, ident)
        if item.get('kind') != 'photo' or item.get('context') != 'health':
            raise media.MediaError(400, 'Select meal photos, not recordings or other attachments.')
        # Re-encode bounded copies, with no metadata. Originals remain private.
        with Image.open(io.BytesIO(data)) as source:
            source.thumbnail((1280, 1280))
            clean = Image.new('RGB', source.size)
            clean.paste(source.convert('RGB'))
            buffer = io.BytesIO()
            clean.save(buffer, format='JPEG', quality=80)
        encoded = base64.b64encode(buffer.getvalue()).decode('ascii')
        if len(encoded) > 1800000:
            raise media.MediaError(413, 'Meal photo is too large to analyze.')
        photos.append({'mediaType': 'image/jpeg', 'data': encoded})
    return photos

async def analyze(photos, caption):
    try:
        origin = coach.service_origin()
        async with asyncio.timeout(coach.COACH_TIMEOUT_SECONDS):
            token = await run_in_threadpool(coach._service_id_token, origin)
            async with httpx.AsyncClient(timeout=httpx.Timeout(50, connect=5), follow_redirects=False, trust_env=False) as client:
                async with client.stream('POST', origin + '/meal-analysis', json={'photos': photos, 'caption': caption}, headers={'Authorization': f'Bearer {token}'}) as response:
                    if response.status_code != 200:
                        raise coach.CoachUnavailable()
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 16000:
                            raise coach.CoachUnavailable()
        return MealEstimate.model_validate_json(body).model_dump()
    except Exception:
        raise coach.CoachUnavailable() from None


def nutrition_context(snapshot):
    # Only saved photo-derived numeric estimates are approved for Coach, not
    # arbitrary health notes, photo IDs, captions or recordings.
    rows = []
    for note in snapshot.notes:
        d = note.get('data') or {}
        if note.get('deleted') or note.get('kind') != 'meal' or d.get('nutritionSource') != 'photo-estimate-reviewed':
            continue
        day = coach._date(note.get('date'))
        end = coach._date(snapshot.as_of)
        if not day or not end or not 0 <= (end - day).days < 14:
            continue
        values = coach._metrics(d, ('calories', 'proteinG', 'carbsG', 'fatG'))
        if values:
            rows.append({'date': day.isoformat(), **values})
    return {'entries': rows[-100:], 'basis': 'User-reviewed photo estimates, not measured intake. Logs may be incomplete; never interpret missing meals as zero or infer a calorie deficit.'}
