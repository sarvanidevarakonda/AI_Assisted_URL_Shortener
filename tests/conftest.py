import os

# ─── MUST be set BEFORE importing main / database / anything from app ───
PG_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/shortener_test",
)
REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15")

os.environ["ENV"] = "test"
os.environ["DATABASE_URL"] = PG_URL
os.environ["REDIS_URL"] = REDIS_URL
os.environ["DISABLE_BACKGROUND_WORKER"] = "1"
# ────────────────────────────────────────────────────────────────────────

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from redis import Redis

import main
from database import get_db
from app.security.auth import _hash

import app.api.routes_urls
import app.api.routes_analytics
import app.worker.click_worker


# ═══════════════════════════════════════════════════════════════════
# Integration fixtures (used by tests/integration/*.py)
# ═══════════════════════════════════════════════════════════════════

@pytest.fixture(scope="session")
def setup_postgres_db():
    """Creates the test database and runs Alembic migrations."""
    admin_engine = create_engine(
        "postgresql://postgres:postgres@localhost:5432/postgres",
        isolation_level="AUTOCOMMIT",
    )
    with admin_engine.connect() as conn:
        conn.execute(text("DROP DATABASE IF EXISTS shortener_test"))
        conn.execute(text("CREATE DATABASE shortener_test"))
    admin_engine.dispose()

    from alembic.config import Config
    from alembic import command
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", PG_URL)
    command.upgrade(alembic_cfg, "head")
    yield


@pytest.fixture
def real_db(setup_postgres_db):
    engine = create_engine(PG_URL)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.fixture
def real_redis():
    r = Redis.from_url(REDIS_URL)
    r.flushdb()
    yield r
    r.flushdb()
    r.close()


@pytest.fixture
def integration_client(real_db, real_redis, monkeypatch):
    TestSessionLocal = sessionmaker(bind=real_db.bind)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override_get_db

    monkeypatch.setattr(app.api.routes_urls, "redis_client", real_redis)
    monkeypatch.setattr(app.api.routes_analytics, "redis_client", real_redis)
    monkeypatch.setattr(app.worker.click_worker, "redis_client", real_redis)

    with TestClient(main.app) as client:
        yield client

    main.app.dependency_overrides.clear()