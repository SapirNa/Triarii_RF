import logging
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from kombu.exceptions import OperationalError as BrokerError
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import AwareDatetime, ValidationError
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import MAX_BATCH_SIZE, RULES_FILE
from app.db import Base, Observation, Rule, Sensor, engine, get_session
from app.ingestion import ingest
from app.metrics import OBSERVATIONS
from app.rules import load_rules_file, to_columns, to_schema
from app.schemas import (
    IngestResult,
    ItemError,
    Location,
    ObservationIn,
    ObservationOut,
    RuleSchema,
    RuleUpdate,
    SensorOut,
)

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        load_rules_file(session, RULES_FILE)
    yield


app = FastAPI(title="RF Alert Manager - Ingest", lifespan=lifespan)
DbSession = Annotated[Session, Depends(get_session)]


@app.exception_handler(BrokerError)
def broker_unavailable(_: Request, error: BrokerError) -> JSONResponse:
    logger.error("Message broker unavailable: %s", error)
    return JSONResponse({"detail": "message broker unavailable, retry later"}, 503)


@app.post("/api/v1/observations", status_code=201)
def create_observations(
    payload: Annotated[Any, Body(description="One observation or an array of them")],
    response: Response,
    session: DbSession,
) -> IngestResult:
    """Valid items in a batch are stored even if others are rejected.

    201: all accepted, 207: some rejected, 422: all rejected.
    """
    items = payload if isinstance(payload, list) else [payload]
    if not 1 <= len(items) <= MAX_BATCH_SIZE:
        raise HTTPException(422, f"a batch must contain 1 to {MAX_BATCH_SIZE} items")

    valid: list[ObservationIn] = []
    rejected: list[ItemError] = []
    for index, item in enumerate(items):
        try:
            valid.append(ObservationIn.model_validate(item))
        except ValidationError as error:
            messages = [
                f"{'.'.join(map(str, e['loc'])) or 'observation'}: {e['msg']}"
                for e in error.errors()
            ]
            rejected.append(ItemError(index=index, errors=messages))

    new = ingest(session, valid) if valid else 0
    OBSERVATIONS.labels("accepted").inc(new)
    OBSERVATIONS.labels("duplicate").inc(len(valid) - new)
    OBSERVATIONS.labels("rejected").inc(len(rejected))
    if rejected:
        response.status_code = 207 if valid else 422
    return IngestResult(accepted=new, duplicates=len(valid) - new, rejected=rejected)


@app.get("/api/v1/observations")
def list_observations(
    session: DbSession,
    sensor_id: str | None = None,
    min_mhz: float | None = None,
    max_mhz: float | None = None,
    start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ObservationOut]:
    query = select(Observation)
    if sensor_id is not None:
        query = query.where(Observation.sensor_id == sensor_id)
    if min_mhz is not None:
        query = query.where(Observation.frequency_mhz >= min_mhz)
    if max_mhz is not None:
        query = query.where(Observation.frequency_mhz <= max_mhz)
    if start is not None:
        query = query.where(Observation.timestamp >= start)
    if end is not None:
        query = query.where(Observation.timestamp <= end)
    query = query.order_by(Observation.timestamp.desc(), Observation.observation_id)
    return [
        ObservationOut(
            observation_id=row.observation_id,
            sensor_id=row.sensor_id,
            timestamp=row.timestamp,
            frequency_mhz=row.frequency_mhz,
            bandwidth_khz=row.bandwidth_khz,
            power_dbm=row.power_dbm,
            location=Location(lat=row.lat, lon=row.lon),
        )
        for row in session.scalars(query.limit(limit).offset(offset))
    ]


@app.get("/api/v1/sensors")
def list_sensors(session: DbSession) -> list[SensorOut]:
    return [
        SensorOut(sensor_id=row.sensor_id, last_seen=row.last_seen)
        for row in session.scalars(select(Sensor).order_by(Sensor.sensor_id))
    ]


@app.get("/api/v1/rules")
def list_rules(session: DbSession) -> list[RuleSchema]:
    return [to_schema(row) for row in session.scalars(select(Rule).order_by("rule_id"))]


@app.post("/api/v1/rules", status_code=201)
def create_rule(rule: RuleSchema, session: DbSession) -> RuleSchema:
    created = session.scalar(
        insert(Rule)
        .values(**to_columns(rule))
        .on_conflict_do_nothing()
        .returning(Rule.rule_id)
    )
    if created is None:
        raise HTTPException(409, "rule already exists")
    session.commit()
    return rule


@app.put("/api/v1/rules/{rule_id}")
def update_rule(rule_id: str, body: RuleUpdate, session: DbSession) -> RuleSchema:
    rule = session.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(404, "rule not found")
    for name, value in to_columns(body).items():
        setattr(rule, name, value)
    session.commit()
    return to_schema(rule)


@app.delete("/api/v1/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: str, session: DbSession) -> None:
    rule = session.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(404, "rule not found")
    session.delete(rule)
    session.commit()


@app.get("/health")
def health(response: Response) -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = 503
        return {"status": "unhealthy", "service": "ingest", "database": "unavailable"}
    return {"status": "ok", "service": "ingest", "database": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
