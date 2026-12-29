"""Running the API on Vercel: settings, chunked uploads, cron retention, client IP, email."""

import hashlib
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.db.session import _engine_options
from app.main import create_app
from app.models import Import, StoredFile
from app.routes import auth as auth_routes
from app.routes import imports as import_routes
from app.routes import internal as internal_routes
from tests.conftest import make_token, settings_for_tests

HEADERS = {"Authorization": f"Bearer {make_token('vercel-owner')}"}
ORDERS = (
    "external_order_id,ordered_at,status,currency,external_customer_id\n"
    + "".join(f"O{i},2026-10-01T12:00:00+05:30,paid,INR,\n" for i in range(1, 400))
).encode()
ITEMS = (
    "external_order_id,external_line_id,sku,quantity,unit_price,line_discount\n"
    + "".join(f"O{i},L{i},SKU-1,1,100.00,0\n" for i in range(1, 400))
).encode()


# --- settings -----------------------------------------------------------------------------


def test_vercel_defaults_to_inline_jobs_database_storage_and_tmp(monkeypatch):
    for name in ("STORAGE_BACKEND", "JOBS_INLINE", "JOB_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STORAGE_LOCAL_ROOT", "./.local_storage")  # as copied from .env.example
    s = settings_for_tests(vercel=True)
    assert (s.jobs_inline, s.storage_backend, s.storage_local_root) == (
        True,
        "database",
        "/tmp/insightos",
    )
    assert s.job_timeout_seconds == 300
    explicit = settings_for_tests(vercel=True, storage_local_root="/tmp/other", jobs_inline=False)
    assert explicit.storage_local_root == "/tmp/other" and explicit.jobs_inline is False


def test_startup_checks(monkeypatch):
    def start(**overrides):
        monkeypatch.setattr("app.main.get_settings", lambda: settings_for_tests(**overrides))
        return create_app()

    start(vercel=True, api_env="production")  # inline jobs allowed on Vercel
    with pytest.raises(RuntimeError, match="no worker"):
        start(vercel=True, jobs_inline=False)
    with pytest.raises(RuntimeError, match="share no disk"):
        start(vercel=True, storage_backend="local")
    with pytest.raises(RuntimeError, match="jobs belong on the worker"):
        start(api_env="production", jobs_inline=True)  # still refused off Vercel


def test_engine_options_on_vercel():
    url = "postgresql+psycopg://u:p@db/x"
    options = _engine_options(url, on_vercel=True)
    assert options["pool_size"] == 2
    args = options["connect_args"]
    assert args["connect_timeout"] == 10 and args["keepalives"] == 1  # dead sockets fail fast
    assert "prepare_threshold" not in args  # prepared statements stay on
    assert "pool_size" not in _engine_options(url, on_vercel=False)
    assert "connect_args" not in _engine_options(url, on_vercel=False)
    assert (
        _engine_options(url, on_vercel=True, prepared_statements=False)["connect_args"][
            "prepare_threshold"
        ]
        is None
    )


# --- chunked uploads ------------------------------------------------------------------------


def _new_import(c) -> str:
    ws = c.post("/api/v1/workspaces", json={"name": "V"}, headers=HEADERS).json()["id"]
    store = c.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=HEADERS,
    ).json()["id"]
    return c.post(
        f"/api/v1/stores/{store}/imports",
        json={
            "files": [
                {"kind": "orders", "filename": "o.csv"},
                {"kind": "order_items", "filename": "i.csv"},
            ]
        },
        headers=HEADERS,
    ).json()["id"]


def _send_parts(c, imp: str, kind: str, content: bytes, size: int) -> int:
    parts = [content[i : i + size] for i in range(0, len(content), size)]
    for index, part in reversed(list(enumerate(parts))):  # order of arrival must not matter
        r = c.put(
            f"/api/v1/imports/{imp}/files/{kind}/parts/{index}",
            content=part,
            headers={**HEADERS, "Content-Type": "application/octet-stream"},
        )
        assert r.status_code == 200, r.text
    return len(parts)


def _complete(c, imp: str, kind: str, parts: int, content: bytes | None = None):
    body = {"filename": f"{kind}.csv", "parts": parts}
    if content is not None:
        body["sha256"] = hashlib.sha256(content).hexdigest()
    return c.post(f"/api/v1/imports/{imp}/files/{kind}/complete", json=body, headers=HEADERS)


def test_file_sent_in_parts_is_assembled_validated_and_committed(api, admin_sessions):
    imp = _new_import(api)
    for kind, content in (("orders", ORDERS), ("order_items", ITEMS)):
        n = _send_parts(api, imp, kind, content, size=5000)
        assert n > 1
        r = _complete(api, imp, kind, n, content)
        assert r.status_code == 200, r.text
        uploaded = r.json()["counts"]["uploaded_files"][kind]
        assert uploaded["bytes"] == len(content)
        assert uploaded["sha256"] == hashlib.sha256(content).hexdigest()

    with admin_sessions() as db:  # parts are removed once assembled
        assert (
            db.scalar(
                select(func.count())
                .select_from(StoredFile)
                .where(StoredFile.key.contains("/parts/"))
            )
            == 0
        )

    assert api.post(f"/api/v1/imports/{imp}/validate", headers=HEADERS).status_code == 202
    assert api.post(f"/api/v1/imports/{imp}/confirm", headers=HEADERS).status_code == 202
    with admin_sessions() as db:
        done = db.get(Import, UUID(imp))
        assert done.status == "succeeded" and done.counts["committed_orders"] == 399


def test_missing_part_and_checksum_mismatch_are_rejected(api):
    imp = _new_import(api)
    n = _send_parts(api, imp, "orders", ORDERS, size=4000)
    r = _complete(api, imp, "orders", n + 1)
    assert r.status_code == 400 and r.json()["code"] == "parts_mismatch"
    r = _complete(api, imp, "orders", n - 1)
    assert r.status_code == 400 and r.json()["code"] == "parts_mismatch"

    r = _complete(api, imp, "orders", n, ORDERS + b"tampered")
    assert r.status_code == 422 and r.json()["code"] == "checksum_mismatch"
    # The parts are gone after a mismatch: the client must send the file again.
    assert _complete(api, imp, "orders", n).json()["code"] == "parts_mismatch"


def test_part_limits(api, monkeypatch):
    imp = _new_import(api)
    url = f"/api/v1/imports/{imp}/files/orders/parts"
    h = {**HEADERS, "Content-Type": "application/octet-stream"}
    too_big = b"x" * (import_routes.PART_MAX_BYTES + 1)
    assert api.put(f"{url}/0", content=too_big, headers=h).json()["code"] == "file_too_large"
    assert (
        api.put(f"{url}/{import_routes.MAX_PARTS}", content=b"a", headers=h).json()["code"]
        == "invalid_part"
    )
    assert api.put(f"{url}/0", content=b"", headers=h).json()["code"] == "empty_part"

    monkeypatch.setattr(import_routes, "MAX_FILE_BYTES", 10)
    assert api.put(f"{url}/0", content=b"123456", headers=h).status_code == 200
    assert api.put(f"{url}/0", content=b"1234567", headers=h).status_code == 200  # replacing a part
    r = api.put(f"{url}/1", content=b"12345", headers=h)
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"


def test_parts_need_editor_access_to_the_import(api):
    imp = _new_import(api)
    stranger = {
        "Authorization": f"Bearer {make_token('someone-else')}",
        "Content-Type": "application/octet-stream",
    }
    assert (
        api.put(
            f"/api/v1/imports/{imp}/files/orders/parts/0", content=b"a", headers=stranger
        ).status_code
        == 404
    )


def test_binary_file_sent_in_parts_is_still_rejected(api):
    imp = _new_import(api)
    content = b"PK\x03\x04" + b"\x00" * 9000
    n = _send_parts(api, imp, "orders", content, size=4000)
    r = _complete(api, imp, "orders", n)
    assert r.status_code == 422 and r.json()["code"] == "unsupported_format"


# --- cron retention, client IP, email ---------------------------------------------------------


def test_retention_endpoint_needs_the_cron_secret(api, monkeypatch):
    from app.core.config import get_settings
    from app.main import app

    calls = []
    monkeypatch.setattr(
        internal_routes, "run_retention", lambda settings: calls.append(1) or {"chat_messages": 0}
    )
    assert api.get("/api/v1/internal/retention").status_code == 404  # disabled without a secret

    app.dependency_overrides[get_settings] = lambda: settings_for_tests(
        cron_secret="s3cretcronvalue123"
    )
    assert api.get("/api/v1/internal/retention").status_code == 401
    assert (
        api.get("/api/v1/internal/retention", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )
    ok = api.get(
        "/api/v1/internal/retention", headers={"Authorization": "Bearer s3cretcronvalue123"}
    )
    assert ok.status_code == 200 and ok.json()["totals"] == {"chat_messages": 0} and calls == [1]


def _request(headers: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host="10.0.0.1"))


def test_client_ip_comes_from_x_forwarded_for_only_on_vercel(monkeypatch):
    forwarded = {"x-forwarded-for": "203.0.113.7, 10.1.1.1"}
    monkeypatch.setattr(auth_routes, "get_settings", lambda: settings_for_tests(vercel=True))
    assert auth_routes._client_ip(_request(forwarded)) == "203.0.113.7"
    assert auth_routes._client_ip(_request({})) == "10.0.0.1"
    monkeypatch.setattr(auth_routes, "get_settings", lambda: settings_for_tests())
    assert auth_routes._client_ip(_request(forwarded)) == "10.0.0.1"  # spoofable elsewhere


def test_email_is_sent_before_responding_on_vercel(monkeypatch):
    sent, queued = [], []
    monkeypatch.setattr(auth_routes, "send_email", lambda settings, message: sent.append(message))
    tasks = SimpleNamespace(add_task=lambda *args: queued.append(args))
    auth_routes._send_after_response(tasks, settings_for_tests(vercel=True), "m1")
    auth_routes._send_after_response(tasks, settings_for_tests(), "m2")
    assert sent == ["m1"] and len(queued) == 1
