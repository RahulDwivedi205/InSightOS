# InsightOS Production Deployment Checklist

For the Render + Vercel setup, follow `docs/deployment.md`; `render.yaml` covers steps 2 to 4.
For Vercel only, follow `docs/deployment-vercel.md`: `python -m app.predeploy` replaces steps 2 and 3.

1. **Sign-in**
   - Set `AUTH_JWT_SECRET` in the API environment to at least 32 random bytes
     (`python -c "import secrets; print(secrets.token_urlsafe(48))"`); the API refuses to start
     in production without it. Store it as a secret, never in Git. Rotating it signs everyone out.
   - Passwords are hashed with Argon2id; refresh tokens are stored only as SHA-256 hashes.
   - Run the API behind your proxy with `uvicorn --proxy-headers --forwarded-allow-ips=<proxy>`
     so login rate limits see the real client IP.
   - Password reset and email verification send through Resend: set `EMAIL_BACKEND=resend`,
     `RESEND_API_KEY`, `EMAIL_FROM` (an address on a verified domain) and `APP_BASE_URL`.
2. **PostgreSQL**
   - Run migrations with admin credentials:
     `alembic upgrade head`
   - Apply least-privilege role:
     `psql "$DATABASE_ADMIN_URL" -f infra/docker/init-app-role.sql`
   - Point the API and worker `DATABASE_URL` at `insightos_app` (never a superuser) so RLS is strictly enforced.
3. **Redis & Worker**
   - Provision Redis (e.g., Upstash or managed Redis) and set `REDIS_URL`.
   - Deploy `worker/Dockerfile` alongside `apps/api/Dockerfile`.
4. **API & Frontend**
   - Set `API_ENV=production` (disables `/api/v1/docs`) and restrict `API_CORS_ORIGINS` to your production frontend URL.
   - Configure readiness probe on `GET /api/v1/ready` and liveness probe on `GET /api/v1/health`.
   - Deploy `apps/web` to Vercel (manual dev JWT box is hidden automatically in production builds).
   - If the API and worker run on separate hosts, set `STORAGE_BACKEND=database` on both.
   - AI analyst: set `ANTHROPIC_API_KEY`; review `ANALYST_MODEL` and `ANALYST_MONTHLY_BUDGET_USD`.
5. **Load testing** (see `docs/benchmarks/README.md`)
   - Generate the 100k-line reference dataset outside Git:
     `python scripts/generate_demo.py --out data/raw/synthetic_100k --orders 50000 --days 365`
   - Run `scripts/benchmark.py` against a staging API; every entry in `meets_targets` must be true.
6. **Data protection**
   - Run the restore drill (`scripts/backup_drill.py`, `docs/backups.md`) against a real Render
     export before launch, and quarterly after that.
   - Retention runs daily on the worker (raw CSVs 30 days, chats 90, audit 180); confirm the
     worker log shows `retention_scheduled` after the first deploy.
   - The web app sends a Content-Security-Policy; set `NEXT_PUBLIC_API_BASE_URL` before building.
7. **AI analyst**
   - Run `python -m evals.analyst_eval --engine claude` and `--holdout` once the key is set and
     check the PRD §8.2 targets (`docs/evals/README.md`). Per-user question limits default to
     10 a minute and 100 an hour.
