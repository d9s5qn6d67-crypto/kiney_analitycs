from __future__ import annotations

from telegram.ext import Application

from kiney_bot.core.router import register_handlers
from kiney_bot.core.settings import load_settings


def build_application() -> Application:
    settings = load_settings()

    app = Application.builder().token(settings.bot_token).build()
    register_handlers(app)
    return app

def run_polling() -> None:
    app = build_application()

    print("Deleting webhook...")
    app.bot.delete_webhook(drop_pending_updates=True)

    print("Kiney bot polling started")
    app.run_polling()

def run_polling() -> None:
    app = build_application()
    app.run_polling()


if __name__ == "__main__":
    run_polling()
