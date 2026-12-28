# Deploying InsightOS: Render + Vercel + Resend + Claude

| Piece | Where | Defined in |
|---|---|---|
| API (FastAPI) | Render web service | `render.yaml`, `apps/api/Dockerfile` |
| Worker (imports, forecasts, anomaly scans) | Render background worker | `render.yaml`, `worker/Dockerfile` |
| PostgreSQL 16 | Render Postgres | `render.yaml` |
| Redis (job queue, login rate limits, analyst spend) | Render Key Value | `render.yaml` |
| Web app (Next.js) | Vercel | `apps/web` |
| Email (password reset, verification) | Resend | `EMAIL_*`, `RESEND_API_KEY` |
| AI analyst | Claude API (Anthropic) | `ANTHROPIC_API_KEY`, `ANALYST_*` |

Everything on Render runs in the Singapore region, the closest to India. Check current prices at
render.com/pricing before you start: the Blueprint uses the smallest paid plans, because the
worker, Key Value and pre-deploy migrations need a paid plan.

## Before you start

1. Push this repository to GitHub.
2. **Anthropic API key**: create one at platform.claude.com → API keys. Set a monthly spend limit
   there as well; InsightOS also stops calling Claude once `ANALYST_MONTHLY_BUDGET_USD`
   (default $15) is reached in a month and answers with its rule-based engine instead.
3. **Resend**: create an account at resend.com, add your domain (Domains → Add) and create the
   DNS records it shows. Create an API key with "Sending access". Until a domain is verified,
   Resend only delivers to your own address.

## 1. Render: API, worker, database, Redis

1. In Render: **New → Blueprint**, pick the repository. Render reads `render.yaml`.
2. It asks for the values marked `sync: false`:

   | Variable | Value |
   |---|---|
   | `API_CORS_ORIGINS` | Your Vercel URL, e.g. `https://insightos.vercel.app` (you can fill this in after step 2 and redeploy) |
   | `APP_BASE_URL` | The same Vercel URL |
   | `ANTHROPIC_API_KEY` | Your Anthropic key |
   | `RESEND_API_KEY` | Your Resend key |
   | `EMAIL_FROM` | e.g. `InsightOS <hello@yourdomain.com>`, on the domain you verified |

3. Apply. Render creates the database and Redis, builds both images, runs
   `python -m app.predeploy` (migrations, then a check that the database role cannot bypass
   row-level security) and starts the API. `AUTH_JWT_SECRET` is generated for you.
4. Check: `https://<your-api>.onrender.com/api/v1/ready` returns `{"status":"ready", ...}`.

If the pre-deploy step stops with "role ... is a superuser or has BYPASSRLS", the database user
Render gave you can bypass tenant isolation. Create a least-privilege role with
`infra/docker/init-app-role.sql` (change its password first), and set `DATABASE_URL` on the API
and worker to connect as that role.

## 2. Vercel: the web app

1. In Vercel: **Add New → Project**, import the repository.
2. Set **Root Directory** to `apps/web`. Vercel detects Next.js.
3. Add the environment variable `NEXT_PUBLIC_API_BASE_URL` =
   `https://<your-api>.onrender.com/api/v1`.
4. Deploy. If your Vercel URL differs from what you gave Render, update `API_CORS_ORIGINS` and
   `APP_BASE_URL` on the Render API service (Environment tab).

## 3. Check it end to end

1. Open the Vercel URL and sign up. The confirmation email should arrive from `EMAIL_FROM`.
2. Log out, use **Forgot password?** on the login page, and follow the emailed link.
3. Create a store, import the demo data or a CSV, and watch the import finish (the worker does it).
4. Ask the analyst "What were net sales last week?". The answer should carry
   "Answered by Claude, checked against your data".

## Settings reference

| Variable | Default | Meaning |
|---|---|---|
| `STORAGE_BACKEND` | `local` | `database` keeps uploads and model files in Postgres so API and worker need no shared disk (set by the Blueprint). |
| `ANALYST_MODEL` | `claude-opus-5-6` | `claude-sonnet-5-6` or `claude-haiku-5-5` cost less and answer faster; change the two prices below with it. |
| `ANALYST_EFFORT` | `medium` | `low` answers faster and cheaper. |
| `ANALYST_MONTHLY_BUDGET_USD` | `15` | Spending cap per calendar month; `0` turns it off. |
| `ANALYST_INPUT_USD_PER_MTOK` / `ANALYST_OUTPUT_USD_PER_MTOK` | `4` / `20` | Prices used to estimate spend (Opus 5.6). |
| `EMAIL_BACKEND` | `console` | `resend` sends real email (set by the Blueprint). |
| `WEB_CONCURRENCY` | `1` | Uvicorn worker processes for the API. |

Claude Opus 5.6 requires your Anthropic organization to allow 30-day data retention. The analyst
sends Claude only aggregated tool results (totals, rankings, forecasts) and the merchant's
question, never raw orders or customer details. Tell pilot merchants that Anthropic processes
analyst questions (PRD §13).

## Not covered yet

- Automatic deletion of old raw uploads (PRD retention proposal: 30 days).
- A Content-Security-Policy header for the web app.
- Backups beyond what your Render Postgres plan includes; test a restore before launch.
