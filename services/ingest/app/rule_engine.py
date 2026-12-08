"""Decides whether an observation triggers a power_threshold rule.

All calculations use the observation timestamp, never the arrival time.
"""

from datetime import timedelta
from uuid import NAMESPACE_OID, uuid5

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import Observation, Rule, Signal


def matches(rule: Rule, observation: Observation) -> bool:
    return (
        rule.min_mhz <= observation.frequency_mhz <= rule.max_mhz
        and observation.power_dbm > rule.threshold_dbm
    )


def continuous_run(
    observations: list[Observation], target: Observation, max_gap: timedelta
) -> list[Observation]:
    """Return the observations around target with no gap longer than max_gap.

    The input must include target and be sorted by timestamp.
    """
    start = end = next(
        i
        for i, item in enumerate(observations)
        if item.observation_id == target.observation_id
    )
    while (
        start > 0
        and observations[start].timestamp - observations[start - 1].timestamp <= max_gap
    ):
        start -= 1
    while (
        end < len(observations) - 1
        and observations[end + 1].timestamp - observations[end].timestamp <= max_gap
    ):
        end += 1
    return observations[start : end + 1]


def evaluate(session: Session, rule: Rule, observation: Observation) -> dict | None:
    """Return the message to send to Alerts, or None if no alert is due.

    The caller must hold a lock on the rule, so that two requests cannot create
    the same signal.
    """
    tolerance_mhz = rule.tolerance_khz / 1000
    resolve_after = timedelta(seconds=rule.resolve_after_s)
    # A signal that is already considered gone cannot continue a run.
    max_gap = min(timedelta(seconds=rule.max_gap_s), resolve_after)

    signal = session.scalar(
        select(Signal)
        .where(
            Signal.rule_id == rule.rule_id,
            Signal.frequency_mhz.between(
                observation.frequency_mhz - tolerance_mhz,
                observation.frequency_mhz + tolerance_mhz,
            ),
            Signal.first_match <= observation.timestamp + max_gap,
            Signal.last_match >= observation.timestamp - resolve_after,
        )
        .order_by(
            func.abs(Signal.frequency_mhz - observation.frequency_mhz),
            Signal.last_match.desc(),
        )
        .limit(1)
    )
    if signal:
        signal.first_match = min(signal.first_match, observation.timestamp)
        signal.last_match = max(signal.last_match, observation.timestamp)
        return _message(rule, signal, [observation])

    # Not a known signal yet: check whether it has persisted long enough.
    min_duration = timedelta(seconds=rule.min_duration_s)
    window = min_duration + max_gap
    nearby = session.scalars(
        select(Observation)
        .where(
            Observation.timestamp.between(
                observation.timestamp - window, observation.timestamp + window
            ),
            Observation.frequency_mhz.between(
                max(rule.min_mhz, observation.frequency_mhz - tolerance_mhz),
                min(rule.max_mhz, observation.frequency_mhz + tolerance_mhz),
            ),
            Observation.power_dbm > rule.threshold_dbm,
        )
        .order_by(Observation.timestamp, Observation.observation_id)
    ).all()
    run = continuous_run(list(nearby), observation, max_gap)
    if run[-1].timestamp - run[0].timestamp < min_duration:
        return None

    signal = Signal(
        # Derived from the observation, so a retried request gets the same ID.
        signal_id=uuid5(NAMESPACE_OID, f"{rule.rule_id}|{observation.observation_id}"),
        rule_id=rule.rule_id,
        frequency_mhz=observation.frequency_mhz,
        first_match=run[0].timestamp,
        last_match=run[-1].timestamp,
    )
    session.add(signal)
    session.flush()
    return _message(rule, signal, run)


def _message(rule: Rule, signal: Signal, observations: list[Observation]) -> dict:
    return {
        "rule_id": rule.rule_id,
        "signal_id": str(signal.signal_id),
        "severity": rule.severity,
        "resolve_after_s": rule.resolve_after_s,
        "frequency_mhz": signal.frequency_mhz,
        "observations": [
            {
                "observation_id": str(item.observation_id),
                "sensor_id": item.sensor_id,
                "timestamp": item.timestamp.isoformat(),
                "frequency_mhz": item.frequency_mhz,
                "bandwidth_khz": item.bandwidth_khz,
                "power_dbm": item.power_dbm,
                "lat": item.lat,
                "lon": item.lon,
            }
            for item in observations
        ],
    }
