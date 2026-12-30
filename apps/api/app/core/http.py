from fastapi import Request

from app.core.config import Settings


def client_ip(request: Request, settings: Settings) -> str:
    """The caller's address, for rate limits and request logs."""
    if settings.vercel:
        # Vercel puts the client's address in X-Forwarded-For and overwrites any value the
        # client sent, so it cannot be spoofed; request.client is Vercel's own proxy.
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    # Behind a proxy, run uvicorn with --proxy-headers so this is the real client address.
    return request.client.host if request.client else "unknown"
