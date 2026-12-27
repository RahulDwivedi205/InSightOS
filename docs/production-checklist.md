# InsightOS Production Deployment Checklist

1. **Supabase Project**
   - Create a Supabase project and enable Email Auth.
   - Set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` in `apps/web/.env.local` (or Vercel).
   - Set `SUPABASE_URL`, `SUPABASE_JWKS_URL`, and `SUPABASE_JWT_SECRET` in the API environment.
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
5. **Load Testing**
   - Generate a synthetic 100k-order dataset outside Git:
     `python scripts/generate_demo.py --out data/raw/synthetic_100k --orders 100000`
