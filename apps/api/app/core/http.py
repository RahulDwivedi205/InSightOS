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


def etag_for(*parts: object) -> str:
    return '"' + "-".join(str(p) for p in parts) + '"'


def not_modified(request: Request, etag: str) -> bool:
    """Whether the client's If-None-Match already names this representation."""
    header = request.headers.get("if-none-match", "")
    if not header:
        return False
    if header.strip() == "*":
        return True
    return etag in {tag.strip().removeprefix("W/") for tag in header.split(",")}


def if_match_version(request: Request) -> int | None:
    """The version in an If-Match header ("3", "v3" or W/"3"), or None if absent."""
    header = request.headers.get("if-match")
    if not header:
        return None
    tag = header.strip().removeprefix("W/").strip('"').removeprefix("v")
    try:
        return int(tag)
    except ValueError:
        from app.core.errors import AppError

        raise AppError(400, "invalid_if_match", "If-Match must be the store version, e.g. \"3\".") from None
