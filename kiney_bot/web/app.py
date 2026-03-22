from __future__ import annotations

import json
import logging
import os
import sys
from functools import lru_cache
from typing import Any, Optional

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from kiney_bot.web.telegram_bridge import process_update


def _setup_logging() -> logging.Logger:
    root = logging.getLogger()

    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        )
        root.addHandler(handler)

    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)

    return logging.getLogger("kiney_api")


logger = _setup_logging()

app = FastAPI(
    title="Kiney API",
    version="0.1.0",
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _pick_update_brief(update: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"update_id": update.get("update_id")}

    msg = update.get("message") or update.get("edited_message")
    if isinstance(msg, dict):
        out["kind"] = "message"
        out["chat_id"] = (msg.get("chat") or {}).get("id")
        out["from_id"] = (msg.get("from") or {}).get("id")
        out["text"] = msg.get("text")
        return out

    cq = update.get("callback_query")
    if isinstance(cq, dict):
        out["kind"] = "callback_query"
        out["from_id"] = (cq.get("from") or {}).get("id")
        out["data"] = cq.get("data")
        msg2 = cq.get("message") or {}
        if isinstance(msg2, dict):
            out["chat_id"] = (msg2.get("chat") or {}).get("id")
            out["message_id"] = msg2.get("message_id")
        return out

    out["kind"] = "other"
    out["keys"] = list(update.keys())
    return out


@lru_cache(maxsize=1)
def _get_webhook_secret() -> str:
    secret_path = "/run/secrets/tg_webhook_secret"
    try:
        if os.path.exists(secret_path):
            with open(secret_path, "r", encoding="utf-8") as f:
                return (f.read() or "").strip()
    except Exception:
        logger.exception("Failed to read webhook secret from %s", secret_path)

    return (os.getenv("TG_WEBHOOK_SECRET") or "").strip()


@app.post("/tg/webhook")
async def tg_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: Optional[str] = Header(default=None),
) -> JSONResponse:
    secret = _get_webhook_secret()
    if secret:
        if not x_telegram_bot_api_secret_token or x_telegram_bot_api_secret_token != secret:
            logger.warning("TG webhook: forbidden (bad or missing secret token)")
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)

    try:
        payload = await request.json()
    except Exception:
        body = await request.body()
        logger.exception("TG webhook: failed to parse json; body=%s", body[:500])
        return JSONResponse({"ok": True}, status_code=200)

    if not isinstance(payload, dict):
        logger.warning("TG webhook: non-dict payload type=%s", type(payload))
        return JSONResponse({"ok": True}, status_code=200)

    brief = _pick_update_brief(payload)
    logger.info("TG webhook received: %s", json.dumps(brief, ensure_ascii=False))

    try:
        await process_update(payload)
    except Exception:
        logger.exception("TG webhook: error while processing update in PTB")

    return JSONResponse({"ok": True}, status_code=200)
