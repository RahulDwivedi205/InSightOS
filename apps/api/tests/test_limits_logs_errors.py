"""Rate limits that hold without Redis, request logs that are actually written, and one error
format for every failure."""

import json
import logging

import pytest
from redis.exceptions import RedisError

from app.auth import ratelimit
from app.auth.ratelimit import (
    UNCOUNTABLE,
    DatabaseRateLimiter,
    FailClosed,
    MemoryRateLimiter,
    RedisRateLimiter,
)
from app.core.config import get_settings
from app.core.logging import JsonFormatter
from app.routes import auth as auth_routes
from tests.conftest import settings_for_tests

UNREACHABLE_REDIS = "redis://127.0.0.1:1/0"


def test_database_limiter_counts_per_key_and_window(db_engines):
    limiter = DatabaseRateLimiter(db_engines[0])
    assert [limiter.hit("k", 60) for _ in range(3)] == [1, 2, 3]
    assert limiter.count("k") == 3
    assert limiter.hit("other", 60) == 1


def test_database_limiter_starts_a_new_window_after_expiry(db_engines):
    limiter = DatabaseRateLimiter(db_engines[0])
    limiter.hit("k", 0)  # a window that has already ended
    assert limiter.count("k") == 0
    assert limiter.hit("k", 60) == 1


def test_redis_down_falls_back_instead_of_allowing():
    fallback = MemoryRateLimiter()
    limiter = RedisRateLimiter(UNREACHABLE_REDIS, fallback=fallback)
    assert [limiter.hit("k", 60) for _ in range(3)] == [1, 2, 3]
    assert limiter.count("k") == 3
    assert limiter.active == "memory"  # Redis is skipped until its pause ends


def test_no_working_backend_refuses():
    class Broken(MemoryRateLimiter):
        def hit(self, key, window_seconds):
            raise RedisError("down")

        def count(self, key):
            raise RedisError("down")

    limiter = FailClosed(Broken())
    assert limiter.hit("k", 60) == UNCOUNTABLE
    assert limiter.count("k") == UNCOUNTABLE


def test_login_is_throttled_when_redis_is_down(api, db_engines, monkeypatch):
    """The reviewer's case: no Redis, 40 wrong passwords. They must not all get through."""
    limiter = FailClosed(RedisRateLimiter(UNREACHABLE_REDIS, fallback=DatabaseRateLimiter(db_engines[0])))
    monkeypatch.setattr(auth_routes, "get_rate_limiter", lambda *_: limiter)
    api.post("/api/v1/auth/signup", json={"email": "victim@example.com", "password": "correct horse battery"})

    codes = [
        api.post("/api/v1/auth/login", json={"email": "victim@example.com", "password": f"guess-{i}"}).status_code
        for i in range(40)
    ]
    assert codes[: auth_routes.LOGIN_EMAIL_FAILURES] == [401] * auth_routes.LOGIN_EMAIL_FAILURES
    assert set(codes[auth_routes.LOGIN_EMAIL_FAILURES :]) == {429}
    # Even the right password waits out the window once the account is locked.
    right = api.post("/api/v1/auth/login", json={"email": "victim@example.com", "password": "correct horse battery"})
    assert right.status_code == 429


def test_api_wide_rate_limit(api):
    from app.main import app

    app.dependency_overrides[get_settings] = lambda: settings_for_tests(api_rate_limit_per_minute=3)
    ratelimit.get_rate_limiter.cache_clear()
    ok = [api.get("/api/v1/workspaces") for _ in range(3)]
    assert [r.headers["X-RateLimit-Remaining"] for r in ok] == ["2", "1", "0"]
    blocked = api.get("/api/v1/workspaces")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "60"
    assert blocked.json()["code"] == "rate_limited"
    assert api.get("/api/v1/health").status_code == 200  # probes are never limited


@pytest.fixture()
def records():
    captured: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record):
            captured.append(record)

    handler = Capture()
    logger = logging.getLogger("insightos.api")
    logger.addHandler(handler)
    yield captured
    logger.removeHandler(handler)


def test_every_request_is_logged(api, records):
    r = api.get("/api/v1/health", headers={"X-Request-ID": "req_trace_me"})
    assert r.headers["X-Request-ID"] == "req_trace_me"
    line = next(rec for rec in records if rec.getMessage() == "http_request")
    assert line.levelno == logging.INFO
    assert (line.method, line.path, line.status, line.request_id) == ("GET", "/api/v1/health", 200, "req_trace_me")
    assert line.duration_ms >= 0


def test_insightos_logs_are_switched_on():
    """INFO records reach a stdout handler: before, the root logger dropped them."""
    logger = logging.getLogger("insightos.api")
    assert logger.isEnabledFor(logging.INFO)
    assert any(h.get_name() == "insightos-stdout" for h in logging.getLogger("insightos").handlers)


def test_log_lines_are_json_with_extra_fields():
    record = logging.makeLogRecord(
        {"name": "insightos.api", "levelname": "INFO", "msg": "http_request", "status": 200, "path": "/x"}
    )
    entry = json.loads(JsonFormatter().format(record))
    assert entry["msg"] == "http_request" and entry["status"] == 200 and entry["path"] == "/x"
    assert entry["level"] == "info" and "ts" in entry


def _assert_error_shape(body: dict, code: str) -> None:
    assert set(body) == {"code", "message", "request_id", "details"}
    assert body["code"] == code and body["message"] and body["request_id"].startswith("req_")


def test_validation_errors_use_the_api_error_format(api, owner_headers):
    r = api.post("/api/v1/workspaces", json={}, headers=owner_headers)
    assert r.status_code == 422
    body = r.json()
    _assert_error_shape(body, "validation_error")
    assert body["details"][0]["field"] == "name"


def test_unknown_route_and_wrong_method_use_the_api_error_format(api):
    _assert_error_shape(api.get("/api/v1/nope").json(), "resource_not_found")
    r = api.delete("/api/v1/health")
    assert r.status_code == 405
    _assert_error_shape(r.json(), "method_not_allowed")


def test_app_errors_keep_their_format(api):
    r = api.get("/api/v1/workspaces")
    assert r.status_code == 401
    _assert_error_shape(r.json(), "missing_auth")


def test_ready_without_redis_when_jobs_run_inline(api, monkeypatch):
    """On Vercel jobs run inline, so a missing Redis slows nothing down: limits use Postgres."""
    from app.routes import health

    live = settings_for_tests(jobs_inline=True, redis_url=UNREACHABLE_REDIS, auth_rate_limit_backend="redis")
    monkeypatch.setattr(health, "get_settings", lambda: live)
    monkeypatch.setattr(health, "get_rate_limiter", lambda *_: FailClosed(RedisRateLimiter(UNREACHABLE_REDIS, MemoryRateLimiter())))
    monkeypatch.setattr(health, "role_bypasses_rls", lambda: False)
    monkeypatch.setattr(health.engine, "connect", lambda: _FakeConn())
    r = api.get("/api/v1/ready")
    assert r.json()["checks"]["redis"] == "error"
    assert r.json()["checks"]["rate_limits"] == "database"
    assert r.status_code == 200 and r.json()["status"] == "ready"

    live.jobs_inline = False  # with a queue to feed, Redis is required
    assert api.get("/api/v1/ready").status_code == 503


class _FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, *_):
        return None
