from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict

State = Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]
Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class MatchObservation(BaseModel):
    observation_id: UUID
    sensor_id: str
    timestamp: AwareDatetime
    frequency_mhz: float
    bandwidth_khz: float
    power_dbm: float
    lat: float
    lon: float


class MatchMessage(BaseModel):
    """The message sent by Ingest."""

    rule_id: str
    signal_id: UUID
    severity: Severity
    resolve_after_s: int
    frequency_mhz: float
    observations: list[MatchObservation]


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    alert_id: str
    rule_id: str
    state: State
    severity: Severity
    frequency_mhz: float
    sensor_ids: list[str]
    first_seen: datetime
    last_seen: datetime
    occurrences: int
    peak_power_dbm: float
    acknowledged_at: datetime | None
    resolved_at: datetime | None


class Location(BaseModel):
    lat: float
    lon: float


class ObservationOut(BaseModel):
    observation_id: UUID
    sensor_id: str
    timestamp: datetime
    frequency_mhz: float
    bandwidth_khz: float
    power_dbm: float
    location: Location


class AlertDetails(AlertOut):
    observations: list[ObservationOut]
