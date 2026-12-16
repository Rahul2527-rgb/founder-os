"""SQLAlchemy session management and PostgreSQL Row-Level Security (RLS) context."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Generator, Optional
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..config import get_settings


class Base(DeclarativeBase):
    pass


def build_engine(database_url: Optional[str] = None):
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, future=True, connect_args=connect_args)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def set_rls_context(db: Session, user_id: Optional[UUID] = None, bypass_rls: bool = False) -> None:
    """Bind PostgreSQL session-local GUCs for Row-Level Security enforcement."""
    if db.bind is None or db.bind.dialect.name != "postgresql":
        return
    if bypass_rls:
        db.execute(text("SELECT set_config('app.bypass_rls', 'true', true)"))
        db.execute(text("SELECT set_config('app.current_user_id', '', true)"))
    else:
        db.execute(text("SELECT set_config('app.bypass_rls', 'false', true)"))
        uid_str = str(user_id) if user_id else ""
        db.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": uid_str})


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def system_db_session() -> Generator[Session, None, None]:
    """Internal worker/system session with explicit RLS bypass inside a single transaction."""
    db = SessionLocal()
    try:
        set_rls_context(db, bypass_rls=True)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
