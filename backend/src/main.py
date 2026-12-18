"""FounderOS FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
import threading
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .api.v1 import auth, businesses, chat, consent, forecast, ingest, notifications, referral, releases
from .config import get_settings
from .core.redis_client import get_cache
from .db.session import Base, engine

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure tables exist in dev/local startup (Alembic / schema.sql handles production RLS DDL)
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE chat_messages "
                    "ADD COLUMN IF NOT EXISTS session_id UUID REFERENCES chat_sessions(id) ON DELETE CASCADE"
                )
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_chat_messages_session_id ON chat_messages(session_id)")
            )
    if (
        settings.app_env != "testing"
        and "PYTEST_CURRENT_TEST" not in os.environ
        and os.getenv("WHISPER_WARMUP", "false").lower() == "true"
    ):
        threading.Thread(target=chat._warm_whisper, daemon=True).start()
    yield


app = FastAPI(
    title="FounderOS API",
    description="AI-Powered Cash-Flow & Working Capital Action Copilot for MSMEs",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    auth.router,
    businesses.router,
    consent.router,
    ingest.router,
    forecast.router,
    chat.router,
    notifications.router,
    referral.router,
    releases.router,
):
    app.include_router(router, prefix=settings.api_prefix)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "founderos-api"}


@app.get("/ready")
def ready() -> dict[str, str]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable: {exc}",
        ) from exc

    redis_ok = get_cache().ping()
    return {"status": "ready", "db": "ok", "redis": "ok" if redis_ok else "fallback"}
