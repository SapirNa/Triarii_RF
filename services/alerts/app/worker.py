from datetime import UTC, datetime

from celery import Celery
from celery.utils.log import get_task_logger
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import AUTO_RESOLVE_INTERVAL_S, BROKER_URL
from app.db import engine
from app.lifecycle import apply_match, resolve_expired
from app.schemas import MatchMessage

logger = get_task_logger(__name__)

celery = Celery("alerts", broker=BROKER_URL)
celery.conf.update(
    task_default_queue="alerts.matches",
    task_ignore_result=True,
    # Acknowledge a message only after it was processed, so a crash cannot lose it.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "auto-resolve": {
            "task": "alerts.auto_resolve",
            "schedule": AUTO_RESOLVE_INTERVAL_S,
            # After an outage, checks that waited in the queue are dropped. They would
            # resolve alerts whose newer matches are still behind them in the queue.
            "options": {"expires": AUTO_RESOLVE_INTERVAL_S * 2},
        }
    },
)


@celery.task(
    name="alerts.process_match",
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    retry_backoff_max=30,
    max_retries=None,
)
def process_match(message: dict) -> None:
    with Session(engine) as session:
        match = MatchMessage.model_validate(message)
        alert = apply_match(session, match, datetime.now(UTC))
        if alert:
            logger.info(
                "Alert %s %s: %d occurrences",
                alert.alert_id,
                alert.state,
                alert.occurrences,
            )


@celery.task(name="alerts.auto_resolve")
def auto_resolve() -> None:
    with Session(engine) as session:
        for alert_id in resolve_expired(session, datetime.now(UTC)):
            logger.info("Alert %s RESOLVED automatically", alert_id)
