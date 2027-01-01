import os
from collections.abc import Generator

os.environ.setdefault("EXTRACTION_POLLER_ENABLED", "false")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.rate_limit import reset_rate_limiters
from app.crud import get_session
from app.main import app

DATABASE_URL = os.getenv("TEST_DATABASE_URL") or "sqlite:///:memory:"

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    DATABASE_URL, connect_args=connect_args, poolclass=StaticPool, echo=False
)

if DATABASE_URL.startswith("sqlite"):
    # Enforce the same FK constraints Postgres does, so cascade gaps surface
    # in tests instead of only in production deployments.
    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


@pytest.fixture(scope="session", autouse=True)
def create_db_and_tables() -> Generator[None]:
    SQLModel.metadata.create_all(engine)
    yield
    SQLModel.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def reset_auth_rate_limiters() -> Generator[None]:
    # Every test calls the auth routes from the same client IP; without a
    # reset, hits would accumulate across tests and trip the limits.
    reset_rate_limiters()
    yield
    reset_rate_limiters()


@pytest.fixture()
def session() -> Generator[Session]:
    with Session(engine) as session:
        yield session


@pytest.fixture()
def client(session: Session) -> Generator[TestClient]:
    def get_session_override():
        yield session

    app.dependency_overrides[get_session] = get_session_override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
