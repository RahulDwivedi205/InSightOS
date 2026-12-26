# InsightOS

Multi-tenant AI analytics platform that transforms e-commerce sales CSVs into verified dashboards, demand forecasts, anomaly alerts, and grounded conversational insights.

## Architecture
- **Frontend**: `apps/web` (Next.js, TypeScript, Tailwind CSS, Supabase Auth)
- **API**: `apps/api` (Python FastAPI, Pydantic, SQLAlchemy, Alembic)
- **Worker**: `worker/` (Redis + RQ background ETL, aggregates, ML training/scoring)
- **ML**: `ml/` (Point-in-time features, seasonal baselines, XGBoost, Isolation Forest)
- **Infra**: `infra/docker/compose.yaml` (PostgreSQL 16 + Redis 7)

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
4. Run Frontend:
   ```bash
   cd apps/web
   npm install
   npm run dev
   ```
