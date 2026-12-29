"""Endpoints for the platform, not for people: Vercel Cron runs data retention through here.

Vercel Cron sends "Authorization: Bearer <CRON_SECRET>". With CRON_SECRET unset the endpoint
does not exist (404), which is the case on Render and locally, where the worker schedules
retention itself.
"""

import hmac
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.retention import run_retention

router = APIRouter(tags=["internal"], include_in_schema=False)


def _require_cron(request: Request, settings: Settings) -> None:
    if not settings.cron_secret:
        raise AppError(status_code=404, code="not_found", message="Not found.")
    sent = request.headers.get("authorization", "")
    if not hmac.compare_digest(sent.encode(), f"Bearer {settings.cron_secret}".encode()):
        raise AppError(status_code=401, code="unauthorized", message="Missing or wrong cron secret.")


@router.api_route("/internal/retention", methods=["GET", "POST"])
async def retention(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, Any]:
    _require_cron(request, settings)
    totals = await run_in_threadpool(run_retention, settings)
    return {"status": "ok", "totals": totals}
