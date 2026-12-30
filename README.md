# InsightOS

Multi-tenant AI analytics platform that transforms e-commerce sales CSVs into verified dashboards, demand forecasts, anomaly alerts, and grounded conversational insights.

**Live:** web app <https://in-sight-os.vercel.app> · API <https://insightos-api-navy.vercel.app/api/v1/health>
(readiness: [`/api/v1/ready`](https://insightos-api-navy.vercel.app/api/v1/ready)). Sign up with any email
address, or open the onboarding page and load the demo store.

## Architecture
- **Frontend**: `apps/web` (Next.js, TypeScript, Tailwind CSS)
- **API**: `apps/api` (Python FastAPI, Pydantic, SQLAlchemy, Alembic). Routes (`app/routes`)
  check access and speak HTTP; database work lives in services (`app/services`, `app/auth/service.py`)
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

## API conventions

Interactive docs at `/api/v1/docs` outside production; the OpenAPI schema is always at `/api/v1/openapi.json`.

- **Errors** have one shape everywhere, including validation errors (422), unknown routes and
  server errors: `{"code", "message", "request_id", "details"}`. `request_id` matches the
  `X-Request-ID` response header and the request's log line.
- **Lists are paginated** with cursors: `?limit=` (1–100, default 50) and `?cursor=`; responses
  are `{"items": [...], "next_cursor": "..." | null}`. Workspaces, stores, members, invitations,
  imports, jobs, alerts, chat sessions and messages.
- **Optimistic locking:** `GET /stores/{id}` returns the store's `version` (and an `ETag`). A
  `PATCH /stores/{id}` must send it back (`"version"` in the body or `If-Match`); if someone else
  saved first the API answers `409 edit_conflict` with the current store in `details.current`
  instead of overwriting their change. No version at all is `428`.
- **Cached reads:** KPI, time-series and product-ranking answers are cached per store
  `data_version` (Redis, or process memory while Redis is down) and carry an `ETag`;
  `If-None-Match` returns `304`. `X-Cache: HIT|MISS` says whether the cache answered. Any import,
  import deletion or timezone change bumps `data_version`, so stale answers are never served.
- **Rate limits:** sign-in (per address and per email), analyst questions (per user) and the
  whole API (`API_RATE_LIMIT_PER_MINUTE` per client address, default 300) answer `429` with
  `Retry-After`. Counters live in Redis and move to Postgres while Redis is unreachable; if
  neither can count, requests are refused rather than let through.
- **Request logs:** one JSON line per request on stdout (method, path, status, duration,
  request id, client address, cache), which Vercel, Render and Docker all collect.
- **Roles:** `owner` > `editor` > `viewer` per workspace. Owners invite by email
  (`POST /workspaces/{id}/invitations`, the response also has the `accept_url` to share if email
  isn't configured), change roles and remove members; the invitee accepts at `/invite` with an
  account for that address (`POST /invitations/accept`). A workspace always keeps an owner.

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
