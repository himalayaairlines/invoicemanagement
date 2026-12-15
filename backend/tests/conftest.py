"""Tests run against a real PostgreSQL database (TEST_DATABASE_URL), migrated with Alembic."""
import os
import tempfile

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:5433/afin_test")
os.environ["APP_ENV"] = "test"
os.environ["CELERY_ALWAYS_EAGER"] = "true"
os.environ["DEMO_LOGIN_ENABLED"] = "false"
os.environ["STORAGE_BACKEND"] = "filesystem"
os.environ["STORAGE_PATH"] = tempfile.mkdtemp(prefix="afin-test-docs-")
os.environ["MAX_UPLOAD_MB"] = "1"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini")), "head")
    yield


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session
        session.rollback()


@pytest.fixture
def world(db):
    from .factory import World
    return World(db)
