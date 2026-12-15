"""Shared types for canonical models: money, time and the base model config."""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StrictInt


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


Paise = StrictInt
"""An amount of money in paise. Strict: floats, bools and strings are rejected, never coerced."""

NonNegPaise = Annotated[StrictInt, Field(ge=0)]
"""A non-negative amount in paise."""

UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""A timezone-aware datetime, normalised to UTC. Naive datetimes are rejected."""

Bps = Annotated[StrictInt, Field(ge=0, le=10_000)]
"""A ratio in basis points (0 to 10,000), used instead of floats for confidences and rates."""


class CanonicalModel(BaseModel):
    """Base for every canonical record: immutable, no unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")
