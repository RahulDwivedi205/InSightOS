"""Shared test database and API client fixtures.

Default: a fresh in-memory SQLite database per test (fast, no services needed).

Postgres mode (used in CI), enabled by setting both variables against a migrated database:
  TEST_DATABASE_URL        least-privilege app role (NOBYPASSRLS): the API runs as this,
                           so row-level security is enforced exactly as in production.
  TEST_DATABASE_ADMIN_URL  owner/superuser: creates the app role, seeds and inspects data
                           in tests, and truncates between tests.
"""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

# Uploads and model artifacts written by jobs go to a throwaway directory, never the repo.
os.environ["STORAGE_LOCAL_ROOT"] = tempfile.mkdtemp(prefix="insightos-tests-")

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.ratelimit import get_rate_limiter
from app.auth.tokens import AUDIENCE, ISSUER
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app
from app.models import Base

get_settings.cache_clear()

TEST_JWT_SECRET = "test-super-secret-jwt-key-32bytes"
PG_APP_URL = os.getenv("TEST_DATABASE_URL")
PG_ADMIN_URL = os.getenv("TEST_DATABASE_ADMIN_URL")
POSTGRES_MODE = bool(PG_APP_URL and PG_ADMIN_URL)
APP_ROLE_SQL = Path(__file__).resolve().parents[3] / "infra" / "docker" / "init-app-role.sql"


def make_token(user_id: str, email: str = "user@example.com") -> str:
    """An access token as the API issues them (long-lived, for tests)."""
    now = datetime.now(UTC)
    return jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": user_id, "email": email, "typ": "access",
         "iat": now, "exp": now + timedelta(days=1)},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


def settings_for_tests(**overrides) -> Settings:
    base = {
        "auth_jwt_secret": TEST_JWT_SECRET,
        "auth_rate_limit_backend": "memory",
        "api_rate_limit_per_minute": 0,  # tests that need the API-wide limit turn it on
        "read_cache_ttl_seconds": 0,  # tests that need the read cache turn it on
        # Never call the real Claude API or send real email from tests.
        "analyst_llm_enabled": False,
        "anthropic_api_key": "",
        "email_backend": "console",
    }
    return Settings(**{**base, **overrides})


@pytest.fixture(scope="session")
def _pg_engines() -> Iterator[tuple[Engine, Engine]]:
    admin = create_engine(PG_ADMIN_URL, pool_pre_ping=True)
    with admin.begin() as conn:
        conn.exec_driver_sql(APP_ROLE_SQL.read_text())
    app_engine = create_engine(PG_APP_URL, pool_pre_ping=True)
    with app_engine.connect() as conn:
        bypass = conn.execute(
            text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).scalar_one()
    assert not bypass, "TEST_DATABASE_URL must use a role that cannot bypass RLS"
    yield admin, app_engine
    app_engine.dispose()
    admin.dispose()


def _truncate_all(admin: Engine) -> None:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with admin.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def db_engines(request) -> Iterator[tuple[Engine, Engine]]:
    """(engine the API uses, engine tests use for seeding/inspection)."""
    if POSTGRES_MODE:
        admin, app_engine = request.getfixturevalue("_pg_engines")
        _truncate_all(admin)
        yield app_engine, admin
        return

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    yield engine, engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def admin_sessions(db_engines) -> sessionmaker[Session]:
    """Sessions for test-side seeding and assertions (bypass RLS in Postgres mode)."""
    return sessionmaker(bind=db_engines[1], autoflush=False, autocommit=False)


@pytest.fixture()
def api(db_engines, tmp_path) -> Iterator[TestClient]:
    app_sessions = sessionmaker(bind=db_engines[0], autoflush=False, autocommit=False)

    def override_get_db() -> Iterator[Session]:
        db = app_sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings_for_tests(
        storage_local_root=str(tmp_path / "quarantine"),
        jobs_inline=True,  # jobs run inside the request; the queue path is tested separately
    )
    get_rate_limiter.cache_clear()  # fresh login-attempt counters for every test
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def bearer(user_id: str, email: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(user_id, email or f'{user_id}@example.com')}"}


@pytest.fixture()
def owner_headers() -> dict[str, str]:
    return bearer("owner-1", "owner@example.com")
