"""Background jobs: lifecycle, retries, tenant binding, queue path, upload hardening."""

import uuid
from uuid import UUID

import pytest
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core.config import get_settings
from app.jobs import handlers, runner
from app.jobs.handlers import Handler, JobFailed
from app.main import app
from app.models import Job
from tests.conftest import make_token, settings_for_tests

HEADERS = {"Authorization": f"Bearer {make_token('jobs-owner')}"}
ORDERS = (
    "external_order_id,ordered_at,status,currency,external_customer_id\n"
    "O1,2026-12-01T12:00:00+05:30,paid,INR,\n"
)
ITEMS = (
    "external_order_id,external_line_id,sku,quantity,unit_price,line_discount\n"
    "O1,L1,SKU-1,2,100.00,0\n"
)


@pytest.fixture()
def client(api, admin_sessions):
    return api, admin_sessions


def _store(c) -> str:
    ws = c.post("/api/v1/workspaces", json={"name": "Jobs"}, headers=HEADERS).json()["id"]
    return c.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=HEADERS,
    ).json()["id"]


def _uploaded_import(c, store_id: str) -> str:
    imp = c.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"files": [{"kind": "orders", "filename": "o.csv"}, {"kind": "order_items", "filename": "i.csv"}]},
        headers=HEADERS,
    ).json()["id"]
    for kind, body in (("orders", ORDERS), ("order_items", ITEMS)):
        r = c.post(
            f"/api/v1/imports/{imp}/files/{kind}",
            files={"file": (f"{kind}.csv", body.encode(), "text/csv")},
            headers=HEADERS,
        )
        assert r.status_code == 200, r.text
    return imp


def _patch_handler(monkeypatch, job_type: str, fn, on_fail=None) -> None:
    monkeypatch.setitem(handlers.HANDLERS, job_type, Handler(fn, on_fail))
    monkeypatch.setattr(runner, "HANDLERS", handlers.HANDLERS)


def test_transient_failure_is_retried_then_succeeds(client, monkeypatch):
    c, _ = client
    store_id = _store(c)
    calls = {"n": 0}

    def flaky(ctx):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("database blip")
        return {"ok": True}

    _patch_handler(monkeypatch, "anomaly.detect", flaky)
    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert (job["status"], job["attempts"], job["result"]) == ("succeeded", 2, {"ok": True})
    assert job["error_code"] is None


def test_retries_exhausted_marks_failed_without_leaking_internals(client, monkeypatch):
    c, _ = client
    store_id = _store(c)

    def broken(ctx):
        raise RuntimeError("password=hunter2 at db-internal-host")

    _patch_handler(monkeypatch, "anomaly.detect", broken)
    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert (job["status"], job["attempts"], job["error_code"]) == ("failed", 3, "internal_error")
    assert "hunter2" not in (job["error_message"] or "")
    fetched = c.get(f"/api/v1/jobs/{job['id']}", headers=HEADERS).json()
    assert fetched["status"] == "failed"


def test_terminal_failure_is_not_retried(client, monkeypatch):
    c, _ = client
    store_id = _store(c)

    def terminal(ctx):
        raise JobFailed("bad_input", "Nothing to do.")

    _patch_handler(monkeypatch, "anomaly.detect", terminal)
    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert (job["status"], job["attempts"], job["error_code"]) == ("failed", 1, "bad_input")


def test_forged_queue_message_and_redelivery_are_noops(client, admin_sessions, monkeypatch, db_engines):
    c, _ = client
    store_id = _store(c)
    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert job["status"] == "succeeded"

    from sqlalchemy.orm import sessionmaker

    worker_sessions = sessionmaker(bind=db_engines[0])
    called = {"n": 0}

    def counting(ctx):
        called["n"] += 1
        return {}

    _patch_handler(monkeypatch, "anomaly.detect", counting)
    # Right job id, wrong workspace: invisible under RLS / rejected by the explicit match.
    assert runner.execute_job(job["id"], str(uuid.uuid4()), session_factory=worker_sessions) is None
    # Redelivery of a finished job: returns the stored result, does not run again.
    with admin_sessions() as db:
        ws_id = str(db.get(Job, UUID(job["id"])).workspace_id)
    runner.execute_job(job["id"], ws_id, session_factory=worker_sessions)
    assert called["n"] == 0


def test_import_commit_queues_store_refresh(client):
    c, _ = client
    store_id = _store(c)
    imp = _uploaded_import(c, store_id)
    assert c.post(f"/api/v1/imports/{imp}/validate", headers=HEADERS).json()["import"]["status"] == "awaiting_confirmation"
    conf = c.post(f"/api/v1/imports/{imp}/confirm", headers=HEADERS).json()
    assert conf["job"]["status"] == "succeeded"

    jobs = c.get(f"/api/v1/stores/{store_id}/jobs", headers=HEADERS).json()["items"]
    refresh = [j for j in jobs if j["type"] == "store.refresh"]
    assert len(refresh) == 1
    assert refresh[0]["status"] == "succeeded"
    assert refresh[0]["payload"]["parent_job_id"] == conf["job"]["id"]
    assert refresh[0]["result"]["forecast_run_id"]


def _redis_available(url: str) -> bool:
    try:
        return bool(Redis.from_url(url, socket_connect_timeout=1).ping())
    except RedisError:
        return False


def test_queue_path_with_real_worker(client, db_engines, monkeypatch, tmp_path):
    """Jobs go through Redis and an RQ worker, not inline."""
    redis_url = get_settings().redis_url
    if not _redis_available(redis_url):
        pytest.skip("Redis not reachable")
    from rq import Queue, SimpleWorker
    from sqlalchemy.orm import sessionmaker

    c, _ = client
    store_id = _store(c)
    queue_name = f"insightos-test-{uuid.uuid4().hex[:8]}"
    app.dependency_overrides[get_settings] = lambda: settings_for_tests(
        storage_local_root=str(tmp_path / "q"),
        jobs_inline=False,
        job_queue_name=queue_name,
        redis_url=redis_url,
    )
    # The worker process would build sessions from DATABASE_URL; point it at the test DB
    # with the same least-privilege role the API uses.
    monkeypatch.setattr(runner, "SessionLocal", sessionmaker(bind=db_engines[0]))

    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert job["status"] == "queued"

    conn = Redis.from_url(redis_url)
    queue = Queue(queue_name, connection=conn)
    try:
        SimpleWorker([queue], connection=conn).work(burst=True)
    finally:
        queue.delete(delete_jobs=True)
    done = c.get(f"/api/v1/jobs/{job['id']}", headers=HEADERS).json()
    assert done["status"] == "succeeded", done
    assert done["attempts"] == 1


def test_queue_outage_returns_503_and_records_failure(client, tmp_path):
    c, sf = client
    store_id = _store(c)
    app.dependency_overrides[get_settings] = lambda: settings_for_tests(
        storage_local_root=str(tmp_path / "q"),
        jobs_inline=False,
        redis_url="redis://127.0.0.1:1/0",  # nothing listens here
    )
    r = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS)
    assert r.status_code == 503
    assert r.json()["code"] == "queue_unavailable"
    with sf() as db:
        job = db.execute(select(Job).where(Job.type == "anomaly.detect")).scalar_one()
        assert (job.status, job.error_code) == ("failed", "queue_unavailable")


@pytest.mark.parametrize(
    ("filename", "content", "status", "code"),
    [
        ("orders.csv", b"PK\x03\x04zipdata", 422, "unsupported_format"),
        ("orders.csv", b"col\x00umn\n", 422, "unsupported_format"),
        ("orders.xlsx", b"a,b\n1,2\n", 422, "unsupported_format"),
        ("orders.csv", b"", 422, "empty_file"),
    ],
)
def test_upload_rejections(client, filename, content, status, code):
    c, _ = client
    store_id = _store(c)
    imp = c.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"files": [{"kind": "orders", "filename": filename}]},
        headers=HEADERS,
    ).json()["id"]
    r = c.post(
        f"/api/v1/imports/{imp}/files/orders",
        files={"file": (filename, content, "text/csv")},
        headers=HEADERS,
    )
    assert (r.status_code, r.json()["code"]) == (status, code)


def test_oversized_upload_is_rejected_while_streaming(client, monkeypatch, tmp_path):
    from app.services.ingestion import storage

    monkeypatch.setattr(storage, "MAX_FILE_BYTES", 1024)
    c, _ = client
    store_id = _store(c)
    imp = c.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"files": [{"kind": "orders", "filename": "o.csv"}]},
        headers=HEADERS,
    ).json()["id"]
    r = c.post(
        f"/api/v1/imports/{imp}/files/orders",
        files={"file": ("o.csv", ORDERS.encode() * 200, "text/csv")},
        headers=HEADERS,
    )
    assert (r.status_code, r.json()["code"]) == (413, "file_too_large")
    # No partial file is left behind to be validated later.
    assert c.post(f"/api/v1/imports/{imp}/validate", headers=HEADERS).status_code == 400


def _set_import_queued(sf, imp: str, with_live_job: bool) -> None:
    from app.models import Import

    with sf() as db:
        row = db.get(Import, UUID(imp))
        row.status = "queued"
        if with_live_job:
            db.add(Job(
                workspace_id=row.workspace_id, store_id=row.store_id, type="import.commit",
                status="queued", idempotency_key=f"t-{uuid.uuid4()}", payload={"import_id": imp},
            ))
        db.commit()


def test_cannot_delete_import_while_its_job_is_live(client):
    c, sf = client
    store_id = _store(c)
    imp = _uploaded_import(c, store_id)
    _set_import_queued(sf, imp, with_live_job=True)
    r = c.delete(f"/api/v1/imports/{imp}", headers=HEADERS)
    assert (r.status_code, r.json()["code"]) == (409, "import_in_progress")


def test_import_orphaned_by_lost_job_is_recoverable(client):
    c, sf = client
    store_id = _store(c)
    imp = _uploaded_import(c, store_id)
    _set_import_queued(sf, imp, with_live_job=False)
    assert c.delete(f"/api/v1/imports/{imp}", headers=HEADERS).status_code == 200


def test_stalled_job_is_failed_and_replaced(client):
    from datetime import UTC, datetime, timedelta

    c, sf = client
    store_id = _store(c)
    with sf() as db:
        from app.models import Store

        store = db.get(Store, UUID(store_id))
        stale = Job(
            workspace_id=store.workspace_id, store_id=store.id, type="anomaly.detect",
            status="processing", idempotency_key="stale-1", payload={},
        )
        db.add(stale)
        db.flush()
        stale.updated_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        stale_id = str(stale.id)

    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert job["id"] != stale_id and job["status"] == "succeeded"
    old = c.get(f"/api/v1/jobs/{stale_id}", headers=HEADERS).json()
    assert (old["status"], old["error_code"]) == ("failed", "stalled")


def test_idempotency_key_same_body_replays_different_body_conflicts(client):
    c, _ = client
    store_id = _store(c)
    body = {"files": [{"kind": "orders", "filename": "o.csv"}]}
    h = {**HEADERS, "Idempotency-Key": "k-1"}
    first = c.post(f"/api/v1/stores/{store_id}/imports", json=body, headers=h)
    again = c.post(f"/api/v1/stores/{store_id}/imports", json=body, headers=h)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["id"] == again.json()["id"]
    other = c.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"files": [{"kind": "products", "filename": "p.csv"}]},
        headers=h,
    )
    assert other.status_code == 409


def _job_row(sf, store_id: str, **fields) -> tuple[str, str]:
    from app.models import Store

    with sf() as db:
        store = db.get(Store, UUID(store_id))
        job = Job(workspace_id=store.workspace_id, store_id=store.id, idempotency_key=str(uuid.uuid4()), **fields)
        db.add(job)
        db.commit()
        return str(job.id), str(store.workspace_id)


def test_killed_worker_on_last_attempt_fails_job_and_frees_import(client):
    from app.models import Import

    c, sf = client
    store_id = _store(c)
    imp = _uploaded_import(c, store_id)
    assert c.post(f"/api/v1/imports/{imp}/validate", headers=HEADERS).status_code == 202
    with sf() as db:
        db.get(Import, UUID(imp)).status = "processing"
        db.commit()
    job_id, ws = _job_row(
        sf, store_id, type="import.commit", status="processing", attempts=3, max_attempts=3,
        payload={"import_id": imp},
    )

    runner.handle_killed_job(job_id, ws, session_factory=sf)

    job = c.get(f"/api/v1/jobs/{job_id}", headers=HEADERS).json()
    assert (job["status"], job["error_code"]) == ("failed", "worker_terminated")
    assert "memory" in job["error_message"]
    # The import can be confirmed again: nothing was committed.
    assert c.get(f"/api/v1/imports/{imp}", headers=HEADERS).json()["status"] == "awaiting_confirmation"


def test_killed_worker_with_attempts_left_is_requeued(client):
    c, sf = client
    store_id = _store(c)
    job_id, ws = _job_row(sf, store_id, type="anomaly.detect", status="processing", attempts=1, max_attempts=3, payload={})

    runner.handle_killed_job(job_id, ws, session_factory=sf)
    job = c.get(f"/api/v1/jobs/{job_id}", headers=HEADERS).json()
    assert (job["status"], job["error_code"]) == ("queued", "retrying")

    # A forged workspace resolves to nothing and changes nothing.
    runner.handle_killed_job(job_id, str(uuid.uuid4()), session_factory=sf)
    assert c.get(f"/api/v1/jobs/{job_id}", headers=HEADERS).json()["status"] == "queued"


def test_polling_a_stalled_job_reports_failure(client):
    from datetime import UTC, datetime, timedelta

    c, sf = client
    store_id = _store(c)
    job_id, _ = _job_row(sf, store_id, type="forecast.run", status="processing", attempts=1, max_attempts=3, payload={})
    with sf() as db:
        db.get(Job, UUID(job_id)).updated_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()

    job = c.get(f"/api/v1/jobs/{job_id}", headers=HEADERS).json()
    assert (job["status"], job["error_code"]) == ("failed", "stalled")
