from __future__ import annotations

from datetime import datetime, timedelta, timezone

from kiney_bot.integrations.db import SessionLocal
from kiney_bot.models.manager_session import ManagerSession


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_authed_until(tg_user_id: int) -> datetime | None:
    with SessionLocal() as db:
        row = db.get(ManagerSession, tg_user_id)
        return row.authed_until if row else None


def is_authed(tg_user_id: int) -> bool:
    until = get_authed_until(tg_user_id)
    return bool(until and until > _now())


def is_locked(tg_user_id: int) -> tuple[bool, datetime | None]:
    with SessionLocal() as db:
        row = db.get(ManagerSession, tg_user_id)
        if not row or not row.locked_until:
            return False, None
        if row.locked_until > _now():
            return True, row.locked_until
        return False, None


def set_authed(tg_user_id: int, ttl_hours: int = 4) -> None:
    until = _now() + timedelta(hours=int(ttl_hours))
    with SessionLocal() as db:
        row = db.get(ManagerSession, tg_user_id)
        if row is None:
            row = ManagerSession(tg_user_id=tg_user_id)
            db.add(row)

        row.authed_until = until
        row.failed_attempts = 0
        row.locked_until = None
        db.commit()


def logout(tg_user_id: int) -> None:
    with SessionLocal() as db:
        row = db.get(ManagerSession, tg_user_id)
        if not row:
            return
        row.authed_until = None
        db.commit()


def minutes_left(tg_user_id: int) -> int:
    until = get_authed_until(tg_user_id)
    if not until:
        return 0
    now = _now()
    if until <= now:
        return 0
    return int((until - now).total_seconds() // 60)


def record_failed_attempt(
    tg_user_id: int,
    max_attempts: int = 5,
    lock_minutes: int = 15,
) -> tuple[int, datetime | None]:
    with SessionLocal() as db:
        row = db.get(ManagerSession, tg_user_id)
        if row is None:
            row = ManagerSession(tg_user_id=tg_user_id)
            db.add(row)
            db.commit()
            db.refresh(row)

        row.failed_attempts = int(row.failed_attempts or 0) + 1

        locked_until = None
        if row.failed_attempts >= int(max_attempts):
            locked_until = _now() + timedelta(minutes=int(lock_minutes))
            row.locked_until = locked_until

        db.commit()
        return row.failed_attempts, locked_until
