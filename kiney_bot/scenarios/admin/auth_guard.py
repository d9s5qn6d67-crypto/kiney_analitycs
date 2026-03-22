from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from kiney_bot.integrations.manager_auth_repo import is_authed
from kiney_bot.shared.access import is_admin


async def require_manager(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    uid = user.id if user else None

    if not is_admin(uid):
        await update.effective_message.reply_text("Эта команда доступна только менеджерам.")
        return False

    if uid and not is_authed(uid):
        await update.effective_message.reply_text("🔑 Требуется вход: /manager")
        return False

    return True
