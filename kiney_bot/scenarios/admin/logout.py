from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from kiney_bot.integrations.audit_repo import add_event
from kiney_bot.integrations.manager_auth_repo import logout
from kiney_bot.scenarios.admin.auth_guard import require_manager


async def cmd_logout(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    uid = user.id if user else None
    if not uid:
        await update.effective_message.reply_text("Ошибка: не удалось определить пользователя.")
        return

    if not await require_manager(update, context):
        return

    logout(uid)
    add_event("manager_logout", uid, meta="cmd")
    await update.effective_message.reply_text("🚪 Вы вышли. Для входа снова: /manager")


def register(app: Application) -> None:
    app.add_handler(CommandHandler("logout", cmd_logout))
