from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import Alert, AlertObservation, Base, engine, get_session
from app.schemas import (
    AlertDetails,
    AlertOut,
    Location,
    ObservationOut,
    Severity,
    State,
)

ALERTS = Gauge("rf_alerts", "Number of alerts, by state", ["state"])


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="RF Alert Manager - Alerts", lifespan=lifespan)
DbSession = Annotated[Session, Depends(get_session)]


@app.get("/api/v1/alerts")
def list_alerts(
    session: DbSession,
    state: State | None = None,
    severity: Severity | None = None,
    sensor_id: str | None = None,
    min_mhz: float | None = None,
    max_mhz: float | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AlertOut]:
    query = select(Alert)
    if state is not None:
        query = query.where(Alert.state == state)
    if severity is not None:
        query = query.where(Alert.severity == severity)
    if sensor_id is not None:
        query = query.where(Alert.sensor_ids.contains([sensor_id]))
    if min_mhz is not None:
        query = query.where(Alert.frequency_mhz >= min_mhz)
    if max_mhz is not None:
        query = query.where(Alert.frequency_mhz <= max_mhz)
    query = query.order_by(Alert.last_seen.desc(), Alert.alert_id)
    rows = session.scalars(query.limit(limit).offset(offset))
    return [AlertOut.model_validate(row) for row in rows]


@app.get("/api/v1/alerts/{alert_id}")
def get_alert(
    alert_id: str,
    session: DbSession,
    observations_limit: Annotated[int, Query(ge=1, le=10_000)] = 1000,
) -> AlertDetails:
    """Includes the newest contributing observations, up to observations_limit."""
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(404, "alert not found")
    rows = session.scalars(
        select(AlertObservation)
        .where(AlertObservation.alert_id == alert_id)
        .order_by(AlertObservation.timestamp.desc(), AlertObservation.observation_id)
        .limit(observations_limit)
    )
    observations = [
        ObservationOut(
            observation_id=row.observation_id,
            sensor_id=row.sensor_id,
            timestamp=row.timestamp,
            frequency_mhz=row.frequency_mhz,
            bandwidth_khz=row.bandwidth_khz,
            power_dbm=row.power_dbm,
            location=Location(lat=row.lat, lon=row.lon),
        )
        for row in rows
    ]
    summary = AlertOut.model_validate(alert).model_dump()
    return AlertDetails(**summary, observations=observations)


def _lock_alert(session: Session, alert_id: str) -> Alert:
    alert = session.get(Alert, alert_id, with_for_update=True)
    if alert is None:
        raise HTTPException(404, "alert not found")
    return alert


@app.post("/api/v1/alerts/{alert_id}/ack")
def acknowledge_alert(alert_id: str, session: DbSession) -> AlertOut:
    alert = _lock_alert(session, alert_id)
    if alert.state == "RESOLVED":
        raise HTTPException(409, "alert is already resolved")
    if alert.state == "OPEN":
        alert.state = "ACKNOWLEDGED"
        alert.acknowledged_at = datetime.now(UTC)
        session.commit()
    return AlertOut.model_validate(alert)


@app.post("/api/v1/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: str, session: DbSession) -> AlertOut:
    alert = _lock_alert(session, alert_id)
    if alert.state != "RESOLVED":
        alert.state = "RESOLVED"
        alert.resolved_at = datetime.now(UTC)
        session.commit()
    return AlertOut.model_validate(alert)


@app.get("/health")
def health(response: Response) -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = 503
        return {"status": "unhealthy", "service": "alerts", "database": "unavailable"}
    return {"status": "ok", "service": "alerts", "database": "ok"}


@app.get("/metrics")
def metrics(session: DbSession) -> Response:
    # Read from the database, because the worker that changes alerts is another process.
    rows = session.execute(select(Alert.state, func.count()).group_by(Alert.state))
    counts = {state: count for state, count in rows}
    for state in ("OPEN", "ACKNOWLEDGED", "RESOLVED"):
        ALERTS.labels(state).set(counts.get(state, 0))
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
