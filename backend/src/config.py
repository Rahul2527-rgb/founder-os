"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FounderOS API"
    app_env: str = "development"
    api_prefix: str = "/api/v1"

    database_url: str = "postgresql+psycopg2://founder:password@localhost:5432/founderos"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: str = "dev-change-this-jwt-secret-in-production-32chars"
    jwt_expire_minutes: int = 1440
    audit_hmac_secret: str = "dev-change-this-audit-hmac-secret-in-production"

    celery_task_always_eager: bool = True
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    whisper_model_size: str = "small"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
