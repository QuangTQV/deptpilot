"""Application settings, read from environment variables only (never from code)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    database_url: str = Field(
        default="postgresql+asyncpg://deptpilot:deptpilot@localhost:5432/deptpilot",
        description="SQLAlchemy async URL.",
    )
    redis_url: str = "redis://localhost:6379/0"
    minio_endpoint: str = "http://localhost:9000"

    health_check_timeout_s: float = 2.0

    # Fernet key (urlsafe base64, 32 bytes) for application-level field encryption (S7).
    field_encryption_key: str = ""
    # Secret for HMAC of one-time codes; must differ from the Fernet key.
    code_hmac_key: str = ""

    session_ttl_s: int = 8 * 3600
    cookie_secure: bool = True
    login_max_attempts: int = 5
    login_window_s: int = 300

    # Telegram Bot API token; the channel is disabled when empty.
    telegram_bot_token: str = ""
    # Bearer token Prometheus must send to /metrics; empty = endpoint open (dev/test only).
    metrics_token: str = ""
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "uploads"


@lru_cache
def get_settings() -> Settings:
    return Settings()
