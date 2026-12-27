FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY apps/api/pyproject.toml ./
RUN pip install --no-cache-dir redis sqlalchemy psycopg[binary] pydantic-settings

COPY worker ./worker

RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

CMD ["python", "-m", "worker.main"]
