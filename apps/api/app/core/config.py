from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # `KEY=` (as copied from .env.example) means "not set": use the default instead of
        # failing to parse "" as a bool/int or silently overriding a URL with "".
        env_ignore_empty=True,
    )

    api_env: str = "development"
    api_cors_origins: str = "http://localhost:3000"
    database_url: str = "postgresql+psycopg://insightos:insightos_dev@localhost:5432/insightos"
    redis_url: str = "redis://localhost:6379/0"
    storage_local_root: str = "./.local_storage"
    # Bundled demo dataset; empty = locate data/fixtures/mini_store in the repository.
    demo_fixture_dir: str = ""

    # Background jobs. jobs_inline runs a job synchronously inside the request instead of
    # queueing it to the worker: for tests and Redis-less local development only.
    jobs_inline: bool = False
    job_queue_name: str = "insightos"
    job_timeout_seconds: int = 900

    # Sign-in: InsightOS issues its own tokens. The secret signs access tokens and must be at
    # least 32 random bytes in production, e.g. `python -c "import secrets;print(secrets.token_urlsafe(48))"`.
    auth_jwt_secret: str = ""
    auth_access_token_minutes: int = 15
    auth_refresh_token_days: int = 30
    # "redis" shares login attempt counters across API processes; "memory" is per process.
    auth_rate_limit_backend: str = "redis"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
