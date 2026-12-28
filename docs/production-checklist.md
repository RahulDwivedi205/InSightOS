# InsightOS Production Deployment Checklist

For the Render + Vercel setup, follow `docs/deployment.md`; `render.yaml` covers steps 2 to 4.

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
5. **Load Testing**
   - Generate a synthetic 100k-order dataset outside Git:
     `python scripts/generate_demo.py --out data/raw/synthetic_100k --orders 100000`
