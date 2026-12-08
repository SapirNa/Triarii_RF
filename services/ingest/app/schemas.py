from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    model_validator,
)

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")]
Frequency = Annotated[float, Field(strict=True, ge=1, le=6000)]
Power = Annotated[float, Field(strict=True, ge=-150, le=30)]
Seconds = Annotated[int, Field(strict=True, ge=0, le=86400)]


def _require_iso_string(value: Any) -> Any:
    # Pydantic also accepts Unix timestamps, which the API does not allow.
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("must be an ISO-8601 string, e.g. 2026-10-06T10:15:30Z")
    return value


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("must be in UTC")
    return value


UtcTimestamp = Annotated[
    AwareDatetime, BeforeValidator(_require_iso_string), AfterValidator(_require_utc)
]


class Location(BaseModel):
    lat: Annotated[float, Field(strict=True, ge=-90, le=90)]
    lon: Annotated[float, Field(strict=True, ge=-180, le=180)]


class ObservationIn(BaseModel):
    sensor_id: Identifier
    timestamp: UtcTimestamp
    frequency_mhz: Frequency
    bandwidth_khz: Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]
    power_dbm: Power
    location: Location


class ObservationOut(BaseModel):
    observation_id: UUID
    sensor_id: str
    timestamp: datetime
    frequency_mhz: float
    bandwidth_khz: float
    power_dbm: float
    location: Location


class SensorOut(BaseModel):
    sensor_id: str
    last_seen: datetime


class ItemError(BaseModel):
    index: int
    errors: list[str]


class IngestResult(BaseModel):
    accepted: int
    duplicates: int
    rejected: list[ItemError]


class Band(BaseModel):
    min_mhz: Frequency
    max_mhz: Frequency

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if self.min_mhz > self.max_mhz:
            raise ValueError("min_mhz must not be greater than max_mhz")
        return self


class RuleUpdate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
    type: Literal["power_threshold"]
    band: Band
    threshold_dbm: Power
    min_duration_s: Seconds
    resolve_after_s: Annotated[Seconds, Field(ge=1)]
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    enabled: bool = True
    max_gap_s: Annotated[Seconds, Field(ge=1)] = 5
    tolerance_khz: Annotated[float, Field(strict=True, ge=0, le=100_000)] = 100.0


class RuleSchema(RuleUpdate):
    rule_id: Identifier
