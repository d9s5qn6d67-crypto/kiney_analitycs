from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from kiney_bot.core.settings import load_settings


Base = declarative_base()

_settings = load_settings()

engine = create_engine(
    _settings.database_url,
    future=True,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    future=True,
)


def init_db() -> None:
    # legacy helper; prefer Alembic migrations for schema changes
    Base.metadata.create_all(bind=engine)


def get_session():
    return SessionLocal()