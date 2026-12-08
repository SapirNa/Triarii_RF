import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://rf:rf@localhost:5432/rf")
os.environ.setdefault("BROKER_URL", "amqp://unused")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import Base, engine
from app.main import app


@pytest.fixture
def client():
    # Starts from an empty database. Never point the tests at real data.
    Base.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def session(client):
    with Session(engine) as db_session:
        yield db_session
