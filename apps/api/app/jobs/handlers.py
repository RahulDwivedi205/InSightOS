"""Job handlers. Each receives a session already bound to the job's workspace (RLS) and the
job row, and returns a JSON-serializable result. Raise JobFailed for terminal, non-retryable
failures; any other exception is treated as transient and retried with backoff."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Import, Job, Store
from app.services.anomalies.detector import detect_rate_anomalies, detect_store_anomalies
from app.services.forecasts.engine import generate_forecast_run
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.storage import staged_file_paths
from app.services.ingestion.validator import validate_import_files
from app.services.intelligence import refresh_customer_models

logger = logging.getLogger("insightos.jobs")

REFRESH_FORECAST_HORIZON = 14


class JobFailed(Exception):
    """Terminal failure: recorded on the job and not retried."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class JobContext:
    db: Session
    job: Job
    # Queue a follow-up job for the same store (runs inline when the parent did).
    enqueue_followup: Callable[[str, dict[str, Any]], None]


def _store(ctx: JobContext) -> Store:
    # Locks the store row so concurrent jobs cannot interleave data_version updates.
    store = ctx.db.execute(
        select(Store).where(Store.id == ctx.job.store_id).with_for_update()
    ).scalar_one_or_none()
    if store is None:
        raise JobFailed("store_not_found", "Store no longer exists.")
    return store


def _import(ctx: JobContext) -> Import:
    imp = ctx.db.get(Import, UUID(ctx.job.payload["import_id"]))
    if imp is None or imp.store_id != ctx.job.store_id:
        raise JobFailed("import_not_found", "Import not found for this store.")
    return imp


def handle_import_validate(ctx: JobContext) -> dict[str, Any]:
    imp = _import(ctx)
    store = _store(ctx)
    files = staged_file_paths(imp.workspace_id, imp.store_id, imp.id, db=ctx.db)
    if not files:
        imp.status = "failed"
        ctx.db.commit()
        raise JobFailed("no_files_uploaded", "No CSV files were uploaded for this import.")

    staged = validate_import_files(files, store_currency=store.currency, mapping=imp.mapping)
    imp.status = "failed" if staged.errors else "awaiting_confirmation"
    imp.counts = {
        **(imp.counts or {}),
        **staged.counts,
        "validation_errors": [e.to_dict() for e in staged.errors[:100]],
    }
    ctx.db.commit()
    return {"import_id": str(imp.id), "import_status": imp.status, "errors": len(staged.errors)}


def on_import_validate_failed(ctx: JobContext) -> None:
    imp = ctx.db.get(Import, UUID(ctx.job.payload["import_id"]))
    if imp is not None and imp.status == "validating":
        imp.status = "failed"


def handle_import_commit(ctx: JobContext) -> dict[str, Any]:
    imp = _import(ctx)
    store = _store(ctx)
    if imp.status == "succeeded":  # redelivered after a successful commit
        return {"import_id": str(imp.id), "data_version": imp.data_version}
    if imp.status not in ("queued", "processing"):
        # e.g. deleted while the job waited in the queue: never resurrect it.
        raise JobFailed("import_not_confirmable", f"Import is '{imp.status}'; nothing to commit.")

    started = time.perf_counter()
    files = staged_file_paths(imp.workspace_id, imp.store_id, imp.id, db=ctx.db)
    fetched = time.perf_counter()
    staged = validate_import_files(files, store_currency=store.currency, mapping=imp.mapping)
    logger.info(
        "commit_prepare import_id=%s fetch_files=%.2f validate=%.2f",
        imp.id,
        fetched - started,
        time.perf_counter() - fetched,
    )
    if staged.errors:
        imp.status = "failed"
        ctx.db.commit()
        raise JobFailed("validation_failed", "Staged files no longer pass validation.")

    imp.status = "processing"
    commit_staged_import(ctx.db, imp, store, staged)
    ctx.db.add(
        AuditEvent(
            workspace_id=store.workspace_id,
            actor_id=ctx.job.payload.get("requested_by", "system"),
            action="import.confirmed",
            target_type="import",
            target_id=str(imp.id),
            metadata_json={"data_version": imp.data_version, "counts": imp.counts},
        )
    )
    ctx.db.commit()
    # PRD §9.2: a successful refresh queues forecasts and anomaly scoring.
    ctx.enqueue_followup("store.refresh", {"reason": "import", "import_id": str(imp.id)})
    return {"import_id": str(imp.id), "data_version": imp.data_version}


def on_import_commit_failed(ctx: JobContext) -> None:
    imp = ctx.db.get(Import, UUID(ctx.job.payload["import_id"]))
    if imp is not None and imp.status in ("queued", "processing"):
        # Nothing was committed (the commit is one transaction): allow confirming again.
        imp.status = "awaiting_confirmation"


def handle_forecast_run(ctx: JobContext) -> dict[str, Any]:
    store = _store(ctx)
    p = ctx.job.payload
    run = generate_forecast_run(
        db=ctx.db,
        store=store,
        horizon_days=int(p["horizon_days"]),
        scope_type=p.get("scope_type", "store"),
        scope_key=p.get("scope_key", "all"),
    )
    return {"run_id": str(run.id), "algorithm": run.algorithm, "data_version": run.data_version}


def handle_anomaly_detect(ctx: JobContext) -> dict[str, Any]:
    store = _store(ctx)
    created = detect_store_anomalies(ctx.db, store)
    created += detect_rate_anomalies(ctx.db, _store(ctx))
    return {
        # New alerts only; anomalies found further back in history are labeled backfill.
        "detected_count": sum(1 for a in created if not a.is_backfill),
        "backfill_count": sum(1 for a in created if a.is_backfill),
        "data_version": store.data_version,
    }


def handle_store_refresh(ctx: JobContext) -> dict[str, Any]:
    store = _store(ctx)
    if store.data_version == 0:
        return {"skipped": "no data"}
    run = generate_forecast_run(ctx.db, store, horizon_days=REFRESH_FORECAST_HORIZON)
    store = _store(ctx)
    created = detect_store_anomalies(ctx.db, store)
    created += detect_rate_anomalies(ctx.db, _store(ctx))
    result: dict[str, Any] = {
        "forecast_run_id": str(run.id),
        "forecast_algorithm": run.algorithm,
        "anomalies_detected": sum(1 for a in created if not a.is_backfill),
        "anomalies_backfilled": sum(1 for a in created if a.is_backfill),
        "data_version": store.data_version,
    }
    # Forecasts and alerts are committed above; a customer-model failure is reported on the job
    # rather than retrying (and repeating) the whole refresh.
    try:
        result["customer_models"] = refresh_customer_models(ctx.db, _store(ctx))
    except Exception as exc:
        ctx.db.rollback()
        logger.exception("customer models failed for store %s", store.id)
        result["customer_models"] = {"error": type(exc).__name__}
    return result


def handle_customers_refresh(ctx: JobContext) -> dict[str, Any]:
    store = _store(ctx)
    if store.data_version == 0:
        return {"skipped": "no data"}
    return refresh_customer_models(ctx.db, store)


@dataclass(frozen=True)
class Handler:
    run: Callable[[JobContext], dict[str, Any]]
    on_final_failure: Callable[[JobContext], None] | None = None


HANDLERS: dict[str, Handler] = {
    "import.validate": Handler(handle_import_validate, on_import_validate_failed),
    "import.commit": Handler(handle_import_commit, on_import_commit_failed),
    "forecast.run": Handler(handle_forecast_run),
    "anomaly.detect": Handler(handle_anomaly_detect),
    "store.refresh": Handler(handle_store_refresh),
    "customers.refresh": Handler(handle_customers_refresh),
}
