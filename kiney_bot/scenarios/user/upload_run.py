from __future__ import annotations

from telegram import Update
from telegram.ext import Application, ContextTypes, MessageHandler, filters

from kiney_bot.services.uploads.upload_service import (
    SUPPORTED_DOC_TYPES,
    process_uploaded_document,
)


async def document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.document or not update.effective_user:
        return

    document = update.message.document
    filename = document.file_name or "file.bin"

    suffix = ""
    if "." in filename:
        suffix = "." + filename.rsplit(".", 1)[-1].lower()

    if suffix not in SUPPORTED_DOC_TYPES:
        await update.message.reply_text("Поддерживаются только файлы .fit, .tcx и .zip")
        return

    await update.message.reply_text("Файл получен. Начинаю обработку...")

    tg_file = await context.bot.get_file(document.file_id)

    try:
        result = await process_uploaded_document(
            tg_user_id=update.effective_user.id,
            telegram_file_id=document.file_id,
            original_filename=filename,
            tg_file=tg_file,
        )
    except Exception as exc:
        await update.message.reply_text(f"Ошибка обработки файла: {exc}")
        return

    await update.message.reply_text(result.message)


def register(app: Application) -> None:
    app.add_handler(MessageHandler(filters.Document.ALL, document_handler))