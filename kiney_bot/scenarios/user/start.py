from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    await update.message.reply_text(
        "Kiney запущен.\n\n"
        "Сейчас доступен базовый режим:\n"
        "/start — старт\n"
        "/privacy — политика обработки данных\n"
        "/forget_me — удалить мои данные"
    )


def register(app: Application) -> None:
    app.add_handler(CommandHandler("start", start_handler))