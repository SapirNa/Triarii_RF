import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://rf:rf@localhost:5432/rf")
os.environ.setdefault("BROKER_URL", "amqp://unused")

import pytest
from fastapi.testclient import TestClient

from app import publisher
from app.db import Base, engine
from app.main import app


@pytest.fixture
def published(monkeypatch):
    messages = []
    monkeypatch.setattr(publisher, "publish_match", messages.append)
    return messages


@pytest.fixture
def client(published):
    # Starts from an empty database. Never point the tests at real data.
    Base.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        yield test_client
