# InsightOS

Multi-tenant AI analytics platform that transforms e-commerce sales CSVs into verified dashboards, demand forecasts, anomaly alerts, and grounded conversational insights.

## Architecture
- **Frontend**: `apps/web` (Next.js, TypeScript, Tailwind CSS)
- **API**: `apps/api` (Python FastAPI, Pydantic, SQLAlchemy, Alembic)
- **Worker**: `worker/` (Redis + RQ background ETL, aggregates, ML training/scoring)
- **ML**: `ml/` (Point-in-time features, seasonal baselines, XGBoost, Isolation Forest)
- **Infra**: `infra/docker/compose.yaml` (PostgreSQL 16 + Redis 7)

Diagram and request flow: [docs/architecture.md](docs/architecture.md).
Database tables and relationships (ER diagram, tenancy): [docs/data-model.md](docs/data-model.md).

## Quickstart (Local)

1. Copy environment variables:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL and Redis:
   ```bash
   docker compose -f infra/docker/compose.yaml up -d
   ```
3. Run API:
   ```bash
   cd apps/api
   python3 -m venv .venv && source .venv/bin/activate
   pip install -e ".[dev]"
   uvicorn app.main:app --reload
   ```
4. Apply migrations, then run the worker (imports, forecasts and anomaly scans are background jobs):
   ```bash
   cd apps/api && source .venv/bin/activate
   alembic upgrade head
   cd ../.. && PYTHONPATH=apps/api python -m worker.main
   ```
   Without Redis/worker, set `JOBS_INLINE=true` in `.env` to run jobs inside the API request (dev only).
5. Run Frontend:
   ```bash
   cd apps/web
   npm install
   npm run dev
   ```

## Deploying

Render (API, worker, Postgres, Redis) + Vercel (web) + Resend (email) + Claude (analyst):
see [docs/deployment.md](docs/deployment.md). `render.yaml` is the Render Blueprint.
Or everything on Vercel (API and web as two projects, Neon Postgres, Upstash Redis):
see [docs/deployment-vercel.md](docs/deployment-vercel.md).

Before launch, work through [docs/production-checklist.md](docs/production-checklist.md):
backups and the restore drill ([docs/backups.md](docs/backups.md)), load benchmarks at the
Render plan's limits ([docs/benchmarks](docs/benchmarks/README.md)) and the AI analyst
evaluation ([docs/evals](docs/evals/README.md)).

## AI analyst

With `ANTHROPIC_API_KEY` set, Claude answers analyst questions by calling the eight allowlisted
read-only tools; every number and date in its answer is checked against the tool output, and an
answer that fails the check twice is replaced by the rule-based engine's. Without a key, or past
the monthly budget (`ANALYST_MONTHLY_BUDGET_USD`), the rule-based engine answers. Questions are rate-limited per user (10 a minute, 100 an hour by default).

## Full stack in Docker

```bash
docker compose -f infra/docker/compose.yaml --profile app up -d --build
```

Starts Postgres, Redis, a one-shot `migrate` service (migrations + least-privilege `insightos_app` role),
the API on port 8000, the worker and the web app at http://localhost:3000 (`apps/web/Dockerfile`,
a standalone Next.js build). API and worker share the `uploads` volume and connect as
`insightos_app`, which cannot bypass row-level security. Change that role's password
(`infra/docker/init-app-role.sql`, `APP_DATABASE_URL`) before any shared deployment.

The browser calls the API directly, so the API address is baked into the web image at build time:
set `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000/api/v1`) before building if the API
is elsewhere, and add the web app's origin to `API_CORS_ORIGINS` if you change `WEB_PORT` (default 3000).

## Background jobs

Long-running work returns `202 Accepted` with a job (`GET /api/v1/jobs/{id}`, `GET /api/v1/stores/{id}/jobs`):

| Endpoint | Job type | Result |
|---|---|---|
| `POST /imports/{id}/validate` | `import.validate` | import moves to `awaiting_confirmation` or `failed` |
| `POST /imports/{id}/confirm` | `import.commit` | commits, then queues `store.refresh` (14-day forecast + anomaly scan) |
| `POST /stores/{id}/forecast-runs` | `forecast.run` | `result.run_id`; read via `GET /stores/{id}/forecasts` |
| `POST /stores/{id}/anomalies/detect` | `anomaly.detect` | `result.detected_count` |

Jobs retry transient failures up to 3 attempts (15s/60s backoff); validation errors fail immediately.
Queue messages carry only `(job_id, workspace_id)`: the worker re-reads everything under RLS.
