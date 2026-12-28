# Build from the repository root: docker build -f worker/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STORAGE_LOCAL_ROOT=/data/uploads

WORKDIR /app

# The worker runs the API package's job handlers, so it installs the same package.
COPY apps/api/pyproject.toml ./
COPY apps/api/app ./app
RUN pip install --no-cache-dir .

COPY worker ./worker

RUN useradd --create-home appuser \
    && mkdir -p /data/uploads \
    && chown -R appuser:appuser /app /data/uploads
USER appuser

CMD ["python", "-m", "worker.main"]
