from collections.abc import Iterator
from datetime import datetime
from typing import ClassVar
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Text, create_engine, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={"connect_timeout": 3, "options": "-c timezone=utc"},
)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {datetime: DateTime(timezone=True)}


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        # Only one active alert per signal.
        Index(
            "uq_alerts_active_signal",
            "rule_id",
            "signal_id",
            unique=True,
            postgresql_where=text("state <> 'RESOLVED'"),
        ),
        Index("ix_alerts_signal", "signal_id"),
        Index("ix_alerts_last_seen", "last_seen"),
    )

    alert_id: Mapped[str] = mapped_column(primary_key=True)
    rule_id: Mapped[str]
    signal_id: Mapped[UUID]
    state: Mapped[str]
    severity: Mapped[str]
    frequency_mhz: Mapped[float]
    sensor_ids: Mapped[list[str]] = mapped_column(ARRAY(Text))
    first_seen: Mapped[datetime]
    last_seen: Mapped[datetime]
    occurrences: Mapped[int]
    peak_power_dbm: Mapped[float]
    resolve_after_s: Mapped[int]
    updated_at: Mapped[datetime]  # When the last match was processed.
    acknowledged_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]


class AlertObservation(Base):
    __tablename__ = "alert_observations"
    __table_args__ = (
        Index("ix_alert_observations_alert_timestamp", "alert_id", "timestamp"),
    )

    # An observation counts once per rule, even if its message arrives twice.
    rule_id: Mapped[str] = mapped_column(primary_key=True)
    observation_id: Mapped[UUID] = mapped_column(primary_key=True)
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.alert_id"))
    sensor_id: Mapped[str]
    timestamp: Mapped[datetime]
    frequency_mhz: Mapped[float]
    bandwidth_khz: Mapped[float]
    power_dbm: Mapped[float]
    lat: Mapped[float]
    lon: Mapped[float]


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
