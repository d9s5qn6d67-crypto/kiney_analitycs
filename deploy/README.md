# Deploy

## Secrets

Рабочие секреты хранятся в `deploy/secrets/` и не должны коммититься в репозиторий.

Ожидаемые файлы:

- `bot_token`
- `database_url`
- `allowed_admins`
- `admin_pin_hash`
- `admin_pin_salt`
- `webhook_base_url` — задел на будущее
- `webhook_secret` — задел на будущее

Формат:

- `bot_token` — одна строка
- `database_url` — одна строка, например `postgresql+psycopg://user:pass@localhost:5432/kiney`
- `allowed_admins` — Telegram ID через запятую
- `admin_pin_hash` — SHA-256 хеш PIN с солью
- `admin_pin_salt` — соль
- `webhook_base_url` / `webhook_secret` — одна строка
