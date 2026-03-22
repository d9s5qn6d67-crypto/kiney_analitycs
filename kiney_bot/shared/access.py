from __future__ import annotations

import os


def _parse_ids(raw: str) -> set[int]:
    ids: set[int] = set()
    for p in (raw or "").split(","):
        p = p.strip()
        if not p:
            continue
        try:
            ids.add(int(p))
        except Exception:
            continue
    return ids


def admin_ids() -> set[int]:
    return _parse_ids(os.getenv("ADMIN_IDS") or os.getenv("ALLOWED_ADMINS") or "")


def is_admin(user_id: int | None) -> bool:
    ids = admin_ids()
    if not ids:
        return True
    return user_id is not None and user_id in ids
