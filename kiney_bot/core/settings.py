from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BASE_DIR.parent
DEFAULT_SECRET_DIR = PROJECT_ROOT / "deploy" / "secrets"


def _read_secret_file(path: Path | None) -> str | None:
    if not path:
        return None
    if not path.exists():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value or None


def _get_secret(name: str, env_name: str, default_file_name: str) -> str | None:
    env_value = os.getenv(env_name)
    if env_value:
        return env_value

    secret_dir = Path(os.getenv("KINEY_SECRET_DIR", str(DEFAULT_SECRET_DIR)))
    custom_file = os.getenv(f"{env_name}_FILE")
    if custom_file:
        file_path = Path(custom_file)
    else:
        file_path = secret_dir / default_file_name

    return _read_secret_file(file_path)


@dataclass(slots=True)
class Settings:
    bot_token: str
    database_url: str
    debug: bool = False


def load_settings() -> Settings:
    bot_token = _get_secret("bot_token", "BOT_TOKEN", "bot_token")
    database_url = os.getenv("DATABASE_URL")
    debug = os.getenv("DEBUG", "false").lower() in {"1", "true", "yes"}

    # Явная проверка обязательных env
    if not bot_token:
        raise RuntimeError("BOT_TOKEN environment variable is not configured")
    if not database_url:
        raise RuntimeError("DATABASE_URL environment variable is not configured")

    return Settings(
        bot_token=bot_token,
        database_url=database_url,
        debug=debug,
    )
