"""Alert state changes: OPEN -> ACKNOWLEDGED -> RESOLVED."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db import Alert, AlertObservation
from app.schemas import MatchMessage


def apply_match(session: Session, message: MatchMessage, now: datetime) -> Alert | None:
    """Update the signal's active alert, or open a new one.

    Returns None if the message contains nothing new.
    """
    ids = [item.observation_id for item in message.observations]
    known = set(
        session.scalars(
            select(AlertObservation.observation_id).where(
                AlertObservation.rule_id == message.rule_id,
                AlertObservation.observation_id.in_(ids),
            )
        )
    )
    new = [item for item in message.observations if item.observation_id not in known]

    # The lock prevents a conflict with a user who acknowledges or resolves the alert.
    alert = session.scalar(
        select(Alert)
        .where(
            Alert.rule_id == message.rule_id,
            Alert.signal_id == message.signal_id,
            Alert.state != "RESOLVED",
        )
        .with_for_update()
    )
    if alert is None:
        # Only a match measured after the last resolution may open a new alert.
        # Otherwise a delayed message would reopen an alert the user just resolved.
        resolved_at = session.scalar(
            select(func.max(Alert.resolved_at)).where(
                Alert.rule_id == message.rule_id, Alert.signal_id == message.signal_id
            )
        )
        if resolved_at:
            new = [item for item in new if item.timestamp > resolved_at]
    if not new:
        return None

    first_seen = min(item.timestamp for item in new)
    last_seen = max(item.timestamp for item in new)
    peak = max(item.power_dbm for item in new)
    sensors = {item.sensor_id for item in new}
    if alert is None:
        alert = Alert(
            alert_id=f"alrt-{uuid4().hex[:12]}",
            rule_id=message.rule_id,
            signal_id=message.signal_id,
            state="OPEN",
            severity=message.severity,
            frequency_mhz=message.frequency_mhz,
            sensor_ids=sorted(sensors),
            first_seen=first_seen,
            last_seen=last_seen,
            occurrences=len(new),
            peak_power_dbm=peak,
            resolve_after_s=message.resolve_after_s,
            updated_at=now,
        )
        session.add(alert)
        session.flush()
    else:
        # min and max keep the values correct when observations arrive out of order.
        alert.first_seen = min(alert.first_seen, first_seen)
        alert.last_seen = max(alert.last_seen, last_seen)
        alert.occurrences += len(new)
        alert.peak_power_dbm = max(alert.peak_power_dbm, peak)
        alert.sensor_ids = sorted(sensors.union(alert.sensor_ids))
        alert.resolve_after_s = message.resolve_after_s
        alert.updated_at = now

    session.add_all(
        AlertObservation(
            rule_id=message.rule_id, alert_id=alert.alert_id, **item.model_dump()
        )
        for item in new
    )
    session.commit()
    return alert


def resolve_expired(session: Session, now: datetime) -> list[str]:
    """Resolve alerts with no matching observation for resolve_after_s seconds.

    The silence is measured from last_seen (event time). updated_at is checked too,
    so an alert stays active while delayed observations are still arriving.
    """
    silent_since = func.greatest(Alert.last_seen, Alert.updated_at)
    resolved = session.scalars(
        update(Alert)
        .where(
            Alert.state != "RESOLVED",
            silent_since + func.make_interval(0, 0, 0, 0, 0, 0, Alert.resolve_after_s)
            <= now,
        )
        .values(state="RESOLVED", resolved_at=now)
        .returning(Alert.alert_id)
    ).all()
    session.commit()
    return list(resolved)
