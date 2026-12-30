# Deploying InsightOS on Vercel only

Everything runs on Vercel: two projects from this repository, plus Postgres and Redis added
from the Vercel Marketplace. (The Render setup in [deployment.md](deployment.md) still works;
pick one.)

| Piece | Where | Defined in |
|---|---|---|
| API (FastAPI), including imports, forecasts and anomaly scans | Vercel project, Root Directory `apps/api` | `apps/api/vercel.json`, `pyproject.toml` (`[tool.vercel]`) |
| Web app (Next.js) | Vercel project, Root Directory `apps/web` | `apps/web` |
| PostgreSQL | Neon, from the Vercel Marketplace | |
| Redis (rate limits, analyst spend) | Upstash, from the Vercel Marketplace | |
| Daily data retention | Vercel Cron → `/api/v1/internal/retention` | `apps/api/vercel.json` |
| Email, AI analyst | Resend, Claude API | `EMAIL_*`, `RESEND_API_KEY`, `ANTHROPIC_API_KEY` |

## How it differs from the Render setup

Vercel runs code only while answering a request, so the API adapts when it sees `VERCEL=1`
(Vercel sets it):

- **No worker.** Validation, commits, metric refreshes, forecasts and anomaly scans run inside
  the request that starts them. A 100,028-line import took 24 s to commit locally in this mode;
  the database is further away on Vercel, so expect somewhat more. A function may run for at
  most 300 s on the Hobby plan (800 s on Pro). A job cut off there is marked failed, and its
  import unlocked, the next time anyone looks at it after about 7 minutes
  (`JOB_TIMEOUT_SECONDS`, 300 on Vercel, plus 2 minutes). There are no automatic retries.
- **Uploads go in parts.** Vercel rejects request bodies over 4.5 MB. The web app sends each CSV
  in parts of at most 4 MiB, which the API stores in Postgres and then assembles and checks
  exactly like a single upload (50 MB limit, format checks, SHA-256 match).
- **Files live in Postgres** (`STORAGE_BACKEND=database`, automatic); `/tmp` is only a cache.
- **Retention runs from Vercel Cron**, daily at 21:30 UTC (03:00 IST), authenticated with
  `CRON_SECRET`.
- **Migrations run from your machine** (`python -m app.predeploy`): Vercel has no pre-deploy step.
- **Login rate limits** use the client address from Vercel's `X-Forwarded-For`, which Vercel
  overwrites so clients cannot fake it.

Vercel's free Hobby plan is for personal, non-commercial use. A pilot with real merchants
probably needs Pro; check vercel.com/pricing.

## 1. Database: Neon

1. Vercel dashboard → **Storage** → create a **Neon** Postgres database. Pick the region
   closest to your users (Singapore for India) and use the same region for the API (step 3).
2. From Neon, copy the **owner** connection string (the default role, e.g. `neondb_owner`).
   Prefer the direct (unpooled) one for migrations.
3. Choose a user name and a long random password for the app's own role, e.g. `insightos_app`
   and `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Build its URL from the
   owner URL by swapping user and password. Use the **pooled** host (contains `-pooler`) for
   the app if Neon offers one, keeping `?sslmode=require`.

The app must not connect as the owner: Neon's owner roles may be able to bypass row-level
security, which would switch tenant isolation off. The API checks this. In production it
answers every request with 503 `tenant_isolation_off`, and `/api/v1/ready` reports
`"tenant_isolation": "bypassed"`, until it connects as a restricted role.

## 2. Create the schema and the app role (from your machine)

```bash
cd apps/api
DATABASE_ADMIN_URL='postgresql://neondb_owner:...@ep-....aws.neon.tech/neondb?sslmode=require' \
DATABASE_URL='postgresql://insightos_app:<app password>@ep-...-pooler....aws.neon.tech/neondb?sslmode=require' \
API_ENV=production .venv/bin/python -m app.predeploy
```

It runs the migrations as the owner, creates `insightos_app` (no superuser, no BYPASSRLS) with
that password if it does not exist, grants it table access, and checks it is bound by
row-level security. Expected output ends with
`role 'insightos_app' is bound by row-level security`.

**Run it again before deploying any change that adds a migration** (a new file in
`apps/api/migrations/versions/`). It is safe to run every time. Keep the owner URL on your
machine only; it is never set on Vercel.

## 3. Redis: Upstash

Recommended, not required. Without Redis the API still enforces every rate limit (counters move
to the `rate_limit_counters` table in Postgres) and caches analytics answers in each function's
memory; `/api/v1/ready` then reports `"redis": "error", "rate_limits": "database"` and stays
ready. With Upstash, limits and cached answers are shared by all instances and cost no database
round trip.

Vercel dashboard → **Storage** → create an **Upstash** Redis database in the same region.
Copy its Redis URL (it starts with `rediss://`, with TLS); this is `REDIS_URL`.

## 4. The API project

1. Vercel → **Add New → Project**, import this repository.
2. **Root Directory**: `apps/api`. Vercel detects FastAPI (entrypoint `app.main:app`).
3. Environment variables:

   | Variable | Value |
   |---|---|
   | `API_ENV` | `production` |
   | `DATABASE_URL` | the app role's URL from step 1 (not the owner) |
   | `REDIS_URL` | the Upstash `rediss://` URL |
   | `AUTH_JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
   | `CRON_SECRET` | 16+ letters and digits, e.g. `python -c "import secrets; print(secrets.token_hex(24))"` |
   | `API_CORS_ORIGINS` | the web app's URL (fill in after step 5, then redeploy) |
   | `APP_BASE_URL` | the same web app URL |
   | `EMAIL_BACKEND` | `resend` |
   | `RESEND_API_KEY`, `EMAIL_FROM` | from Resend, on your verified domain |
   | `ANTHROPIC_API_KEY` | your Anthropic key (optional: without it the rule-based analyst answers) |

   If connecting Neon to this project added its own `DATABASE_URL` (the owner), replace it with
   the app role's URL. Leave `JOBS_INLINE` and `STORAGE_BACKEND` unset; they are set for Vercel
   automatically.
4. In **Settings → Functions**, pick the region you chose for the database.
5. Deploy, then open `https://<api>.vercel.app/api/v1/ready`. It should say `"status": "ready"`
   with `database`, `redis` and `tenant_isolation` all `ok`.

## 5. The web project

1. **Add New → Project**, same repository, **Root Directory** `apps/web`.
2. Environment variable `NEXT_PUBLIC_API_BASE_URL` = `https://<api>.vercel.app/api/v1`, set
   before the first build (it is compiled in, along with the Content-Security-Policy that only
   allows calls to that origin).
3. Deploy. Put the resulting URL into the API project's `API_CORS_ORIGINS` and `APP_BASE_URL`
   and redeploy the API.

## 6. Check it end to end

1. Sign up on the web app; the confirmation email should arrive.
2. Create a store and import a CSV larger than 4.5 MB (e.g. the 100k-line benchmark dataset from
   `python scripts/generate_demo.py --out data/raw/synthetic_100k --orders 50000 --days 365`).
   Validation and commit should finish and the dashboard totals appear.
3. In the API project, **Cron Jobs** shows the retention job; **Run** it once and check the log
   line `retention_done`. On Hobby it fires some time within the scheduled hour.

## Backups

Backups are Neon's: it keeps a restore window (its length depends on the Neon plan) and can
branch or restore the database to an earlier point. Check Neon's documentation for your plan.
The restore drill in [backups.md](backups.md) works against any restored copy with
`--target`. As on Render, the app's role cannot `pg_dump` (forced row-level security).

## Settings reference (Vercel-specific)

| Variable | Default on Vercel | Meaning |
|---|---|---|
| `JOBS_INLINE` | `true` | Jobs run inside the request (no worker). The API refuses `false` on Vercel. |
| `STORAGE_BACKEND` | `database` | Files in Postgres. The API refuses `local` on Vercel. |
| `STORAGE_LOCAL_ROOT` | `/tmp/insightos` | Disk cache; anything outside `/tmp` is replaced, since only `/tmp` is writable. |
| `JOB_TIMEOUT_SECONDS` | `300` | When a job counts as dead; raise it with `maxDuration` in `vercel.json` on Pro. |
| `CRON_SECRET` | none | Enables `/api/v1/internal/retention` for Vercel Cron. |
| `DATABASE_PREPARED_STATEMENTS` | `true` | Set `false` only if your pooler cannot handle prepared statements (imports get several times slower). |
