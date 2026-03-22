from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


async def forget_me_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    await update.message.reply_text(
        "Команда удаления данных принята.\n"
        "На текущем этапе фактическое удаление ещё не подключено.\n"
        "Следующим шагом мы привяжем её к БД."
    )


def register(app: Application) -> None:
    app.add_handler(CommandHandler("forget_me", forget_me_handler))