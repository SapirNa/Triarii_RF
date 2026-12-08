from celery import Celery

from app.config import BROKER_URL

celery = Celery("ingest", broker=BROKER_URL)
celery.conf.update(
    task_ignore_result=True,
    broker_connection_timeout=3,
    # Wait for RabbitMQ to confirm that it has the message.
    broker_transport_options={"confirm_publish": True},
    task_publish_retry_policy={"max_retries": 1, "interval_start": 0.2},
)


def publish_match(message: dict) -> None:
    celery.send_task("alerts.process_match", args=[message], queue="alerts.matches")
