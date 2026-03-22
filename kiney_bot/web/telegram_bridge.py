from __future__ import annotations

import asyncio
import logging
from typing import Any

from telegram import Update
from telegram.ext import Application

from kiney_bot.core.app import build_app

logger = logging.getLogger("kiney_api")

_application: Application | None = None
_ready: bool = False
_init_lock = asyncio.Lock()


def is_ptb_ready() -> bool:
    return _ready and _application is not None


async def get_application() -> Application:
    global _application, _ready

    if _application is not None and _ready:
        return _application

    async with _init_lock:
        if _application is not None and _ready:
            return _application

        logger.info("Initializing PTB application for webhook mode")
        app = build_app(configure_logging=False)

        try:
            await app.initialize()
            await app.start()
        except Exception:
            try:
                await app.shutdown()
            except Exception:
                pass
            _application = None
            _ready = False
            logger.exception("Failed to initialize/start PTB application")
            raise

        _application = app
        _ready = True
        return _application


async def shutdown_application() -> None:
    global _application, _ready

    async with _init_lock:
        if _application is None:
            _ready = False
            return

        app = _application
        _application = None
        _ready = False

        try:
            await app.stop()
        except Exception:
            logger.exception("Error during PTB stop()")

        try:
            await app.shutdown()
        except Exception:
            logger.exception("Error during PTB shutdown()")


async def process_update(raw_update: dict[str, Any]) -> None:
    app = await get_application()
    update = Update.de_json(raw_update, app.bot)
    await app.process_update(update)
