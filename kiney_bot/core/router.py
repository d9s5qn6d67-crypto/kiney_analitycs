from telegram.ext import Application

from kiney_bot.scenarios.user.start import register as register_start
from kiney_bot.scenarios.user.privacy import register as register_privacy
from kiney_bot.scenarios.user.forget_me import register as register_forget_me
from kiney_bot.scenarios.user.upload_run import register as register_upload_run


def register_handlers(app: Application) -> None:
    register_start(app)
    register_privacy(app)
    register_forget_me(app)
    register_upload_run(app)