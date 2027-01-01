"""Bounded private profile input. No personal defaults or owner selectors."""
from typing import Annotated, Literal
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.domain.athlete import EDITABLE_FIELDS, default_athlete
from app.domain.format import parse_hms

class RaceCourse(BaseModel):
    """Evenly spaced heights in meters over this distance, start to finish. Never positions."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    distanceKm: float = Field(gt=0, le=500)
    heightsM: list[Annotated[float, Field(ge=-450, le=9000)]] = Field(min_length=20, max_length=400)


class RaceLeg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sport: str
    distanceKm: float = Field(gt=0, le=500)
    goalSeconds: int | None = Field(default=None, gt=60, le=172800)
    course: RaceCourse | None = None

    @field_validator("sport")
    @classmethod
    def race_leg_sport(cls, value: str) -> str:
        if value not in {"swimming", "cycling", "running"}:
            raise ValueError("Unsupported race leg sport.")
        return value


class RaceGoal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    date: date
    sport: str = "running"
    distanceKm: float = Field(gt=0, le=500)
    goalSeconds: int | None = Field(default=None, gt=60, le=172800)
    legs: list[RaceLeg] = Field(default_factory=list, max_length=5)
    course: RaceCourse | None = None

    @field_validator("sport")
    @classmethod
    def race_sport(cls, value: str) -> str:
        if value not in {"running", "triathlon"}:
            raise ValueError("Unsupported race sport.")
        return value


class ForecastLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=80)
    currentAge: int | None = Field(default=None, ge=18, le=120)
    goalMarathonSeconds: int | None = Field(default=None, ge=7200, le=43200)
    goalTime: str | None = Field(default=None, max_length=12)
    bqTargets: dict | None = None
    bqCutoffBufferSeconds: int | None = Field(default=None, ge=0, le=3600)
    triathlonGoal: str | None = Field(default=None, max_length=160)
    prMarathonSeconds: int | None = Field(default=None, ge=7200, le=86400)
    prTime: str | None = Field(default=None, max_length=12)
    prHalfSeconds: int | None = Field(default=None, ge=1800, le=43200)
    prDate: str | None = Field(default=None, max_length=40)
    prRaceName: str | None = Field(default=None, max_length=120)
    prBuildStart: str | None = Field(default=None, max_length=10)
    prBuildEnd: str | None = Field(default=None, max_length=10)
    timezone: str | None = Field(default=None, max_length=80)
    races: list[RaceGoal] | None = Field(default=None, max_length=20)
    primaryRaceId: str | None = Field(default=None, max_length=40)
    forecastLocation: ForecastLocation | None = None
    forecastLocationMode: Literal["explicit", "recent-activity", "disabled"] | None = None
    forecastWindow: Literal["morning", "all-day"] | None = None
    forecastEarliestStart: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    watchVo2max: float | None = Field(default=None, ge=20, le=95)


    @field_validator("bqTargets")
    @classmethod
    def validate_bq_targets(cls, value):
        if value is None:
            return value
        if set(value) - {"18-34", "35-39", "40-44", "45-49"} or any(type(n) is not int or not 7200 <= n <= 43200 for n in value.values()):
            raise ValueError("Qualifying targets must be supported age groups and valid seconds.")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        if value:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("Choose a valid IANA timezone.") from None
        return value


class ProfileImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schemaVersion: Literal[1]
    athlete: SettingsPatch


def normalized_profile_patch(body: SettingsPatch):
    patch = {}
    # Explicit null clears a personal field; omitted fields retain saved data.
    data = body.model_dump(exclude_unset=True, mode="json")
    for clock_field, seconds_field in (("goalTime", "goalMarathonSeconds"), ("prTime", "prMarathonSeconds")):
        if clock_field in data:
            value = data.pop(clock_field)
            try:
                patch[seconds_field] = parse_hms(value) if value else None
            except (ValueError, TypeError):
                raise ValueError("Enter a valid race time.") from None
    for race in data.get("races") or []:
        for place in (race, *(race.get("legs") or [])):
            if place.get("course", ...) is None:
                del place["course"]  # a course that was taken off leaves nothing behind
    if "races" in data and data["races"] is not None:
        ids = [race["id"] for race in data["races"]]
        if len(ids) != len(set(ids)):
            raise ValueError("Race IDs must be unique.")
        primary = data.get("primaryRaceId")
        if primary and primary not in ids:
            raise ValueError("Primary race must be in the race list.")
    for key, value in data.items():
        if key in EDITABLE_FIELDS:
            patch[key] = default_athlete().get(key) if value is None and default_athlete().get(key) is not None else value
    for key in ("goalMarathonSeconds", "prMarathonSeconds"):
        if patch.get(key) is not None and not 7200 <= patch[key] <= (43200 if key == "goalMarathonSeconds" else 86400):
            raise ValueError("Race time is outside the supported range.")
    return patch

