"""Validated, saved intent for the current-week rules planner."""

from typing import Annotated, Literal
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, model_validator

Weekday = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DEFAULT_DAYS = ["Monday", "Tuesday", "Thursday", "Friday", "Saturday", "Sunday"]


class PlanPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # Null means use recent training; zero explicitly requests a rest week.
    mileageMiles: float | None = Field(default=None, ge=0, le=80, strict=True)
    # With a season plan, a weekly total someone asks for belongs to one week. Those asks are
    # kept here by that week's Monday, written by the server only. mileageMiles then carries
    # the ask for whichever week is being viewed or saved, never a standing total.
    weekMiles: dict[str, Annotated[float, Field(ge=0, le=80, strict=True)]] = Field(default_factory=dict)
    weekFeel: Literal["normal", "recovery", "hard", "sharpening"] = "normal"
    availableDays: list[Weekday] = Field(default_factory=lambda: list(DEFAULT_DAYS))
    doubleDays: list[Weekday] = Field(default_factory=list)
    # Missing day distance means automatic allocation; a value pins that day.
    runDayMiles: dict[Weekday, Annotated[float, Field(gt=0, le=20, strict=True)]] = Field(default_factory=dict)
    datedRunMiles: dict[str, Annotated[float, Field(gt=0, le=20, strict=True)]] = Field(default_factory=dict)
    fullRestDays: list[Weekday] = Field(default_factory=list)
    # Off by default so existing saved preferences never change silently.
    # Two is the recommended regimen; a third session is a short, light one.
    strengthSessions: int = Field(default=0, ge=0, le=3, strict=True)
    strengthEquipment: Literal["bodyweight", "dumbbells", "gym"] = "bodyweight"
    # Preferred lifting days. Empty lets the planner choose. Used first when
    # they pass the placement rules; they can be run days (lift after the run).
    strengthDays: list[Weekday] = Field(default_factory=list)
    runWorkouts: Literal["balanced", "easy"] = "balanced"
    # Easy bike rides, in minutes. rideDays repeat every week; datedRides are one-off
    # rides on an ISO date. A ride sits after the day's run, or on a day without one.
    rideDays: dict[Weekday, Annotated[int, Field(ge=15, le=300, strict=True)]] = Field(default_factory=dict)
    datedRides: dict[str, Annotated[int, Field(ge=15, le=300, strict=True)]] = Field(default_factory=dict)
    note: str = Field(default="", max_length=2000, strict=True)

    @model_validator(mode="after")
    def valid_days(self):
        if len(set(self.availableDays)) != len(self.availableDays) or len(set(self.doubleDays)) != len(self.doubleDays):
            raise ValueError("Each weekday may only appear once.")
        if not set(self.doubleDays).issubset(self.availableDays):
            raise ValueError("Double days must also be available run days.")
        if len(set(self.fullRestDays)) != len(self.fullRestDays):
            raise ValueError("Each full-rest weekday may only appear once.")
        if set(self.fullRestDays) & set(self.availableDays):
            raise ValueError("A full-rest day cannot also be a run day.")
        if len(set(self.strengthDays)) != len(self.strengthDays):
            raise ValueError("Each lifting weekday may only appear once.")
        if set(self.strengthDays) & set(self.fullRestDays):
            raise ValueError("A full-rest day cannot also be a lifting day.")
        if not set(self.runDayMiles).issubset(self.availableDays):
            raise ValueError("Day distances must belong to selected run days.")
        if len(self.weekMiles) > 12:
            raise ValueError("At most 12 weekly asks are kept.")
        for monday in self.weekMiles:
            if date.fromisoformat(monday).isoformat() != monday:
                raise ValueError("Use an ISO date for a weekly ask.")
        if len(self.datedRunMiles)>60:
            raise ValueError("At most 60 dated sessions are supported.")
        for day, distance in self.datedRunMiles.items():
            if date.fromisoformat(day).isoformat()!=day:
                raise ValueError("Use an ISO date for a one-off run.")
            if self.mileageMiles is not None and distance>self.mileageMiles:
                raise ValueError("A dated run cannot exceed the weekly goal.")
        if set(self.rideDays) & set(self.fullRestDays):
            raise ValueError("A full-rest day cannot also be a ride day.")
        if len(self.datedRides) > 60:
            raise ValueError("At most 60 dated rides are supported.")
        for day in self.datedRides:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError("Use an ISO date for a one-off ride.")
        requested = sum(self.runDayMiles.values())
        if requested > 80 or (self.mileageMiles is not None and requested > self.mileageMiles + 0.001):
            raise ValueError("Day distances cannot exceed the weekly goal or 80 miles.")
        return self
