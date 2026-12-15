"""Application settings. Validated at import/startup; production refuses unsafe values."""
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDERS = {"", "change-me", "changeme", "dev-secret-not-for-production", "secret"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "staging", "production"] = "development"
    database_url: str = "postgresql+psycopg://afin:afin@localhost:5432/afin"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "dev-secret-not-for-production"
    session_minutes: int = 480
    cookie_secure: bool = False
    allowed_origins: str = ""  # comma separated; empty = same-origin only

    # Demo sign-in lets anyone assume a seeded synthetic user. Never allowed in production.
    demo_login_enabled: bool = False
    # One-time code that lets the first administrator be created from the sign-in page while the
    # system has no users at all. Empty disables web setup (use `python -m app.cli create-admin`).
    setup_code: str = ""
    # Runs Celery tasks inline in the API process. Local development and tests only.
    celery_always_eager: bool = False

    storage_backend: Literal["filesystem", "s3"] = "filesystem"
    storage_path: str = "./var/documents"
    s3_bucket: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    max_upload_mb: int = 15

    sentry_dsn: str = ""
    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        errors: list[str] = []
        if not self.database_url.startswith("postgresql"):
            errors.append("DATABASE_URL must be a PostgreSQL URL")
        if self.setup_code and len(self.setup_code.strip()) < 12:
            errors.append("SETUP_CODE must be at least 12 characters")
        if self.storage_backend == "s3" and not self.s3_bucket:
            errors.append("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if self.app_env in ("production", "staging"):
            if self.secret_key in _PLACEHOLDERS or len(self.secret_key) < 32:
                errors.append("SECRET_KEY must be a unique value of at least 32 characters")
            if not self.cookie_secure:
                errors.append("COOKIE_SECURE must be true (HTTPS only)")
            if self.celery_always_eager:
                errors.append("CELERY_ALWAYS_EAGER must be false")
            if "*" in self.allowed_origins:
                errors.append("ALLOWED_ORIGINS must not contain a wildcard")
        if self.is_production:
            if self.demo_login_enabled:
                errors.append("DEMO_LOGIN_ENABLED must be false in production")
            if ":afin@" in self.database_url:
                errors.append("DATABASE_URL uses the development password")
            if not self.sentry_dsn:
                errors.append("SENTRY_DSN is required in production (error monitoring)")
        if errors:
            raise ValueError("Invalid configuration: " + "; ".join(errors))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
