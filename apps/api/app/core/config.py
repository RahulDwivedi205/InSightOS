from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The repository's .env (README: `cp .env.example .env` at the root), then one in the current
# directory, which wins. Real environment variables override both.
# (Inside a Docker image the package sits higher up, with no repository around it.)
_PARENTS = Path(__file__).resolve().parents
_REPO_ENV = _PARENTS[4] / ".env" if len(_PARENTS) > 4 else Path(".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_REPO_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # `KEY=` (as copied from .env.example) means "not set": use the default instead of
        # failing to parse "" as a bool/int or silently overriding a URL with "".
        env_ignore_empty=True,
    )

    api_env: str = "development"
    api_cors_origins: str = "http://localhost:3000"
    database_url: str = "postgresql+psycopg://insightos:insightos_dev@localhost:5432/insightos"
    # Owner/admin connection used only by `python -m app.predeploy` to run migrations and create
    # the app's role. Empty: migrate with DATABASE_URL.
    database_admin_url: str = ""
    # Server-side prepared statements make bulk imports several times faster. Turn them off only
    # behind a connection pooler that cannot handle them (PgBouncer older than 1.21 in
    # transaction mode).
    database_prepared_statements: bool = True
    redis_url: str = "redis://localhost:6379/0"
    storage_local_root: str = "./.local_storage"
    # Bundled demo dataset; empty = the copy shipped inside the package (app/demo_data/mini_store).
    demo_fixture_dir: str = ""

    # Background jobs. jobs_inline runs a job synchronously inside the request instead of
    # queueing it to the worker: for tests, Redis-less local development, and Vercel.
    jobs_inline: bool = False
    # Vercel sets VERCEL=1 in every function. There is no worker process and only /tmp is
    # writable there, so jobs run inside the request, files live in Postgres and the disk cache
    # moves to /tmp, unless those settings are given explicitly.
    vercel: bool = False
    # Vercel Cron calls /api/v1/internal/retention with "Authorization: Bearer <CRON_SECRET>".
    # Empty disables that endpoint.
    cron_secret: str = ""
    job_queue_name: str = "insightos"
    job_timeout_seconds: int = 900

    # Sign-in: InsightOS issues its own tokens. The secret signs access tokens and must be at
    # least 32 random bytes in production, e.g. `python -c "import secrets;print(secrets.token_urlsafe(48))"`.
    auth_jwt_secret: str = ""
    auth_access_token_minutes: int = 15
    auth_refresh_token_days: int = 30
    # Guest demo: read-only visitors of the synthetic demo workspace (python -m app.demo_seed).
    guest_session_hours: int = 2
    guest_max_active: int = 300
    guest_signups_per_ip_hour: int = 10
    # Where rate-limit counters live (sign-in, analyst, API-wide): "redis" (falls back to
    # Postgres while Redis is unreachable), "database" (Postgres only, for hosts without Redis)
    # or "memory" (one process: tests and local development).
    auth_rate_limit_backend: str = "redis"
    # Requests a minute one client address may make to the API. 0 turns the limit off.
    api_rate_limit_per_minute: int = 300

    # Request logs: one JSON line per request on stdout. LOG_FORMAT=text for local reading.
    log_level: str = "INFO"
    log_format: str = "json"

    # Server-side cache for analytics reads (KPIs, time series, rankings, forecasts): entries
    # are keyed by the store's data_version, so a new import makes old entries unreachable.
    # Seconds to keep an entry; 0 turns the cache off.
    read_cache_ttl_seconds: int = 600

    # Where uploads and model files live. "local": only on this machine's disk (API and worker
    # must share it). "database": Postgres holds every file and the disk is a cache, so the API
    # and worker can run on separate hosts with no shared disk (Render, any PaaS).
    storage_backend: str = "local"

    # Public URL of the web app: links in emails point here.
    app_base_url: str = "http://localhost:3000"

    # Email (password reset, address verification). "console" logs messages instead of sending
    # them (development); "resend" sends through Resend's API.
    email_backend: str = "console"
    email_from: str = "InsightOS <onboarding@resend.dev>"
    resend_api_key: str = ""

    # AI analyst. With no Anthropic credential the analyst answers with the rule-based engine.
    # ANTHROPIC_API_KEY is read by the Anthropic SDK itself; this flag only reports whether one
    # is configured so the API can decide without making a call.
    anthropic_api_key: str = ""
    # Per-user analyst question limits: each Claude answer costs money.
    analyst_questions_per_minute: int = 10
    analyst_questions_per_hour: int = 100
    # Retention (PRD §13 proposal; see app/retention.py). Runs daily on the worker.
    retention_enabled: bool = True
    retention_raw_upload_days: int = 30
    retention_chat_days: int = 90
    retention_audit_days: int = 180
    analyst_llm_enabled: bool = True
    analyst_model: str = "claude-opus-5-6"
    analyst_effort: str = "medium"  # low | medium | high
    analyst_timeout_seconds: float = 25.0
    # Monthly spending cap for the analyst in US dollars; past it the rule-based engine answers.
    # 0 disables the cap. Prices are per million tokens for the configured model.
    analyst_monthly_budget_usd: float = 15.0
    analyst_input_usd_per_mtok: float = 4.0
    analyst_output_usd_per_mtok: float = 20.0

    @model_validator(mode="after")
    def _vercel_defaults(self) -> "Settings":
        if self.vercel:
            given = self.model_fields_set
            if "jobs_inline" not in given:
                self.jobs_inline = True
            if "storage_backend" not in given:
                self.storage_backend = "database"
            if "job_timeout_seconds" not in given:
                # A function stops at 300 s (Hobby maxDuration): past that a job is dead.
                self.job_timeout_seconds = 300
            if not self.storage_local_root.startswith("/tmp/"):
                # Only /tmp is writable in a Vercel function (a copied ./.local_storage would fail).
                self.storage_local_root = "/tmp/insightos"
        return self

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, url: str) -> str:
        # Hosting providers (Render, Heroku) hand out postgres:// URLs; SQLAlchemy needs the driver.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
