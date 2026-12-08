from collections.abc import Iterator
from datetime import datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={"connect_timeout": 3, "options": "-c timezone=utc"},
)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {datetime: DateTime(timezone=True)}


class Sensor(Base):
    __tablename__ = "sensors"

    sensor_id: Mapped[str] = mapped_column(primary_key=True)
    last_seen: Mapped[datetime]


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        Index("ix_observations_timestamp", "timestamp"),
        Index("ix_observations_sensor_timestamp", "sensor_id", "timestamp"),
    )

    observation_id: Mapped[UUID] = mapped_column(primary_key=True)
    sensor_id: Mapped[str] = mapped_column(ForeignKey("sensors.sensor_id"))
    timestamp: Mapped[datetime]
    frequency_mhz: Mapped[float]
    bandwidth_khz: Mapped[float]
    power_dbm: Mapped[float]
    lat: Mapped[float]
    lon: Mapped[float]


class Rule(Base):
    __tablename__ = "rules"

    rule_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    type: Mapped[str]
    min_mhz: Mapped[float]
    max_mhz: Mapped[float]
    threshold_dbm: Mapped[float]
    min_duration_s: Mapped[int]
    max_gap_s: Mapped[int]
    tolerance_khz: Mapped[float]
    resolve_after_s: Mapped[int]
    severity: Mapped[str]
    enabled: Mapped[bool]


class Signal(Base):
    """A transmission that has persisted long enough to trigger a rule."""

    __tablename__ = "signals"
    __table_args__ = (Index("ix_signals_rule_last_match", "rule_id", "last_match"),)

    signal_id: Mapped[UUID] = mapped_column(primary_key=True)
    rule_id: Mapped[str] = mapped_column(
        ForeignKey("rules.rule_id", ondelete="CASCADE")
    )
    frequency_mhz: Mapped[float]
    first_match: Mapped[datetime]
    last_match: Mapped[datetime]


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
