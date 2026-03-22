from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CommandHandler, ContextTypes

TEXT = (
    "🔐 Персональные данные\n\n"
    "В текущем минимальном контуре платформы сохраняются только технически необходимые данные:\n"
    "• Telegram user id\n"
    "• технические события аудита\n"
    "• сессия доступа менеджера\n\n"
    "Назначение: работа бота, контроль доступа и исполнение требований по удалению данных.\n\n"
    "Командой /forget_me пользователь может инициировать удаление своих данных в рамках текущего контура."
)


def _kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🗑 Удалить мои данные", callback_data="forget:start")]]
    )


async def cmd_privacy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(TEXT, reply_markup=_kb())


def register(app: Application) -> None:
    app.add_handler(CommandHandler("privacy", cmd_privacy))
