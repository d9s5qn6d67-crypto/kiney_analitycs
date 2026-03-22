from __future__ import annotations

from sqlalchemy import select

from kiney_bot.integrations.db import SessionLocal
from kiney_bot.models.audit_event import AuditEvent


def add_event(action: str, tg_user_id: int | None, meta: str | None = None) -> None:
    with SessionLocal() as db:
        db.add(AuditEvent(action=action, tg_user_id=tg_user_id, meta=meta))
        db.commit()


def list_latest(limit: int = 20) -> list[AuditEvent]:
    limit = max(1, min(int(limit), 100))
    with SessionLocal() as db:
        stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
        return list(db.execute(stmt).scalars().all())
