from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from kiney_bot.shared.access import admin_ids, is_admin


async def cmd_whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    uid = user.id if user else None
    configured_admins = sorted(admin_ids())

    lines = [
        f"Ваш Telegram ID: {uid}",
        f"Список админов: {configured_admins if configured_admins else '[не задан, dev-mode разрешает всем]'}",
        f"is_admin: {is_admin(uid)}",
    ]
    await update.effective_message.reply_text("\n".join(lines))


def register_handlers(app: Application) -> None:
    app.add_handler(CommandHandler("whoami", cmd_whoami))
