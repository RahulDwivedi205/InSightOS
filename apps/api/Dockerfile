# Build from the repository root: docker build -f apps/api/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEMO_FIXTURE_DIR=/app/data/fixtures/mini_store \
    STORAGE_LOCAL_ROOT=/data/uploads

WORKDIR /app

COPY apps/api/pyproject.toml ./
COPY apps/api/app ./app
RUN pip install --no-cache-dir .

COPY apps/api/migrations ./migrations
COPY apps/api/alembic.ini ./
COPY data/fixtures ./data/fixtures

RUN useradd --create-home appuser \
    && mkdir -p /data/uploads \
    && chown -R appuser:appuser /app /data/uploads
USER appuser

EXPOSE 8000

# PORT: set by hosts such as Render (default 8000). FORWARDED_ALLOW_IPS: the proxy in front of the
# API whose X-Forwarded-For is trusted, so login rate limits see real client addresses; on a
# platform where only its proxy can reach the container (Render), "*" is correct.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1} --proxy-headers --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-127.0.0.1}"]
