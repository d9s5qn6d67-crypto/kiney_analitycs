from __future__ import annotations

import hashlib
import os

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from zoneinfo import ZoneInfo

from kiney_bot.core.settings import DEFAULT_SECRET_DIR

from kiney_bot.integrations.audit_repo import add_event
from kiney_bot.integrations.manager_auth_repo import (
    get_authed_until,
    is_authed,
    is_locked,
    minutes_left,
    record_failed_attempt,
    set_authed,
)
from kiney_bot.shared.access import is_admin

MSK = ZoneInfo("Europe/Moscow")
ST_MGR_PIN = 9001


def _read_secret(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _pin_hash(pin: str, salt: str) -> str:
    raw = (salt + (pin or "").strip()).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _get_pin_hash_and_salt_for_user(tg_user_id: int | None) -> tuple[str, str]:
    if tg_user_id and is_admin(tg_user_id):
        pin_hash = _read_secret(os.getenv("ADMIN_PIN_HASH_FILE", str(DEFAULT_SECRET_DIR / "admin_pin_hash")))
        salt = _read_secret(os.getenv("ADMIN_PIN_SALT_FILE", str(DEFAULT_SECRET_DIR / "admin_pin_salt")))
        if not pin_hash:
            pin_hash = (os.getenv("ADMIN_PIN_HASH") or "").strip()
        if not salt:
            salt = (os.getenv("ADMIN_PIN_SALT") or "").strip()
        return pin_hash, salt

    return "", ""


async def cmd_manager(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    uid = user.id if user else None

    if not is_admin(uid):
        await update.effective_message.reply_text("Эта команда доступна только менеджерам.")
        return ConversationHandler.END

    if uid and is_authed(uid):
        await update.effective_message.reply_text(
            "✅ Сессия уже активна.\nДоступные команды:\n• /audit\n• /logout\n• /whoami"
        )
        return ConversationHandler.END

    if uid:
        locked, until = is_locked(uid)
        if locked and until:
            await update.effective_message.reply_text(
                f"⛔ Слишком много попыток. Повтори позже.\nБлокировка до: {until.strftime('%d.%m.%Y %H:%M')}"
            )
            add_event("manager_login_locked", uid, meta="locked")
            return ConversationHandler.END

    await update.effective_message.reply_text("🔑 Введите PIN менеджера одним сообщением:")
    return ST_MGR_PIN


async def st_pin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    uid = user.id if user else None

    if not is_admin(uid):
        await update.effective_message.reply_text("Эта команда доступна только менеджерам.")
        return ConversationHandler.END

    pin = (update.effective_message.text or "").strip()
    if not pin:
        await update.effective_message.reply_text("Введите PIN текстом.")
        return ST_MGR_PIN

    pin_hash_expected, salt = _get_pin_hash_and_salt_for_user(uid)
    if not pin_hash_expected or not salt:
        await update.effective_message.reply_text("⚠️ PIN не настроен. Обратитесь к администратору.")
        add_event("manager_login_error", uid, meta="pin_not_configured")
        return ConversationHandler.END

    if _pin_hash(pin, salt) != pin_hash_expected:
        failed, locked_until = record_failed_attempt(uid)
        add_event("manager_login_failed", uid, meta=f"failed={failed}")
        if locked_until:
            await update.effective_message.reply_text("⛔ Слишком много попыток. Доступ временно заблокирован.")
            return ConversationHandler.END
        await update.effective_message.reply_text("❌ Неверный PIN. Попробуйте ещё раз:")
        return ST_MGR_PIN

    ttl_hours = int(os.getenv("MANAGER_AUTH_TTL_HOURS", "4"))
    set_authed(uid, ttl_hours=ttl_hours)
    add_event("manager_login_success", uid, meta=f"ttl_hours={ttl_hours}")

    until = get_authed_until(uid)
    left = minutes_left(uid)

    if until:
        until_msk = until.astimezone(MSK)
        until_str = until_msk.strftime("%d.%m.%Y %H:%M")
        await update.effective_message.reply_text(
            f"✅ Доступ открыт на {ttl_hours} ч.\n"
            f"⏳ Осталось: {left} мин.\n"
            f"🕒 Истечёт (МСК): {until_str}\n\n"
            "Доступные команды:\n• /audit\n• /logout\n• /whoami"
        )
    else:
        await update.effective_message.reply_text(f"✅ Доступ открыт.\n⏳ Осталось: {left} мин.")

    return ConversationHandler.END


def _cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return ConversationHandler.END


def register(app: Application) -> None:
    conv = ConversationHandler(
        entry_points=[CommandHandler("manager", cmd_manager)],
        states={
            ST_MGR_PIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, st_pin)],
        },
        fallbacks=[CommandHandler("cancel", _cancel)],
        allow_reentry=True,
        per_user=True,
        per_chat=True,
        per_message=False,
    )
    app.add_handler(conv, group=-20)
