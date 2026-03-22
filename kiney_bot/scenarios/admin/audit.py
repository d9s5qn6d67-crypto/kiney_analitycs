from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from kiney_bot.integrations.audit_repo import list_latest
from kiney_bot.scenarios.admin.auth_guard import require_manager


async def cmd_audit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_manager(update, context):
        return

    limit = 20
    if context.args and context.args[0].isdigit():
        limit = min(max(int(context.args[0]), 1), 100)

    rows = list_latest(limit=limit)
    if not rows:
        await update.effective_message.reply_text("🧾 Аудит пуст.")
        return

    lines = ["🧾 Аудит (последние события):"]
    for e in rows:
        lines.append(
            f"#{e.id} {e.created_at:%d.%m.%Y %H:%M} | {e.action} | tg_user_id={e.tg_user_id} | {e.meta or '-'}"
        )

    await update.effective_message.reply_text("\n".join(lines))


def register(app: Application) -> None:
    app.add_handler(CommandHandler("audit", cmd_audit))
