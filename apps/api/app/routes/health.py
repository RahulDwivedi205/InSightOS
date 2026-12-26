from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(request: Request) -> dict[str, str]:
    request_id = getattr(request.state, "request_id", "unknown")
    return {
        "status": "ok",
        "service": "insightos-api",
        "request_id": request_id,
    }
