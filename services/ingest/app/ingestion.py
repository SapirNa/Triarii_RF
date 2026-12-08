from uuid import NAMESPACE_OID, uuid5

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import publisher
from app.db import Observation, Rule, Sensor
from app.metrics import MATCHES
from app.rule_engine import evaluate, matches
from app.schemas import ObservationIn


def _to_row(item: ObservationIn) -> dict:
    row = {
        "sensor_id": item.sensor_id,
        "timestamp": item.timestamp,
        "frequency_mhz": item.frequency_mhz,
        "bandwidth_khz": item.bandwidth_khz,
        "power_dbm": item.power_dbm,
        "lat": item.location.lat,
        "lon": item.location.lon,
    }
    # The ID comes from the content, so resending an observation is harmless.
    key = "|".join(str(value) for value in row.values())
    return {"observation_id": uuid5(NAMESPACE_OID, key), **row}


def ingest(session: Session, items: list[ObservationIn]) -> int:
    """Store observations and publish rule matches. Returns how many were new.

    Messages are published before the commit. If RabbitMQ is down, everything is
    rolled back and the sensor can retry without losing a match.
    """
    rows = {row["observation_id"]: row for row in map(_to_row, items)}

    # Rows are always written in sorted order, so concurrent requests cannot deadlock.
    last_seen: dict = {}
    for row in rows.values():
        current = last_seen.get(row["sensor_id"], row["timestamp"])
        last_seen[row["sensor_id"]] = max(current, row["timestamp"])
    upsert = insert(Sensor).values(
        [{"sensor_id": key, "last_seen": last_seen[key]} for key in sorted(last_seen)]
    )
    session.execute(
        upsert.on_conflict_do_update(
            index_elements=[Sensor.sensor_id],
            set_={
                "last_seen": func.greatest(Sensor.last_seen, upsert.excluded.last_seen)
            },
        )
    )
    new_ids = session.scalars(
        insert(Observation)
        .values([rows[key] for key in sorted(rows)])
        .on_conflict_do_nothing()
        .returning(Observation.observation_id)
    ).all()

    new = sorted(
        (Observation(**rows[key]) for key in new_ids), key=lambda o: o.timestamp
    )
    rules = session.scalars(select(Rule).where(Rule.enabled)).all()
    triggered = sorted(
        rule.rule_id for rule in rules if any(matches(rule, item) for item in new)
    )
    published = 0
    for rule_id in triggered:
        # Evaluate one request at a time per rule, using the rule's latest version.
        rule = session.scalar(
            select(Rule)
            .where(Rule.rule_id == rule_id, Rule.enabled)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if rule is None:
            continue
        for item in new:
            if matches(rule, item) and (message := evaluate(session, rule, item)):
                publisher.publish_match(message)
                published += 1
    session.commit()
    MATCHES.inc(published)
    return len(new_ids)
