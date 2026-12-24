# Online Church — Backend

**Быстрый старт:** клонируйте весь репозиторий и запустите из его корня `docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build -d` (сначала `cp deploy/.env.example deploy/.env` и впишите `JWT_SECRET`). Проверьте `http://localhost:8080/health` и Swagger UI `http://localhost:8080/docs`. Backend требует секрет `JWT_SECRET`, подробности — в [инструкции развёртывания](../docs/deployment.md).

**Где узнать больше:** [оглавление документации](../docs/README.md), [OpenAPI](../api/README.md), [стек](../docs/adr/ADR-0001-technology-stack.md), [база данных](../docs/database.md), [правила участия](../CONTRIBUTING.md).


REST API серверной части сервиса «Онлайн-Церковь» (православный приход): церковная лавка, подача записок (треб), пожертвования, запись к священнику и ИИ-консультант.

## Описание проекта
Пользователи регистрируются в системе, просматривают каталог церковной лавки, подают записки о здравии и об упокоении, жертвуют на фонды (1 доллар = 1 блок собора Minecraft), записываются на беседу к священнику и общаются с ИИ-ассистентом. Священники подтверждают записи, администраторы управляют каталогом и пользователями.

## Стек технологий
| Компонент | Технология |
|---|---|
| Язык / фреймворк | Python 3.12, FastAPI, Uvicorn |
| ORM и валидация | SQLAlchemy 2.0, Pydantic v2 |
| База данных | PostgreSQL 16 (`psycopg2-binary`) |
| ИИ-консультант | OpenRouter API (DeepSeek) или The Hive, клиент `httpx` |
| Инфраструктура | Docker, Docker Compose, GitHub Actions (Ruff + Pytest) |

## Запуск
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build        # из корня репозитория
# API:     http://localhost:8080
# Swagger: http://localhost:8080/docs
```

## База данных и каталог
Backend работает с БД через SQLAlchemy (`app/models.py`, `app/db.py`). Адрес задаётся переменной `DATABASE_URL`:
- в Docker Compose это PostgreSQL (`postgres_dwh`): таблицы создаёт `docs/church_db_init.sql`, недостающие (`shop_orders`, `shop_order_lines`) backend добавляет сам при старте;
- локально без Docker это файл SQLite `backend/church_dev.db` (создаётся автоматически, в git не попадает).

При старте пустая таблица `items` заполняется демо-каталогом (`app/data.py`; `SEED_ON_STARTUP=false` отключает). Через БД работают каталог (поиск, фильтры, сортировка), заказы с уменьшением остатков и пожертвования. Пожертвования принимаются только в долларах США (`USD`, константа `CURRENCY` в `app/models.py`).

## Авторизация и роли
Код: `app/core/security.py` (пароли, токены, проверка ролей, лимит запросов), `app/api/auth.py`, `app/api/users.py`, `app/create_admin.py`. Контракт всех эндпоинтов — [docs/API.md](../docs/API.md#авторизация).

- **Пароли** хешируются Argon2id (`pwdlib`). Требования: от `PASSWORD_MIN_LENGTH` (10) до 128 символов, буква и цифра, не совпадает с email или именем пользователя и не входит в `app/data/common_passwords.txt` (всё без учёта регистра). Хеши bcrypt, сохранённые до BE-006, принимаются и при входе заменяются на Argon2id.
- **Email** хранится в нижнем регистре; email и имя пользователя уникальны без учёта регистра (для имени — уникальный индекс на `lower(username)`, чтобы одновременные «Olga» и «olga» не прошли обе).
- **Подтверждение email**: после регистрации уходит письмо (`app/services/mail.py`, настройки `SMTP_*`) со ссылкой `FRONTEND_URL/verify-email#<токен>` на 24 часа. Токен — JWT с отдельным `aud`, в БД не хранится и для входа не годится. До подтверждения можно входить и пользоваться сайтом, но нельзя записаться к священнику (`403 EMAIL_NOT_VERIFIED`). В docker compose письма по умолчанию принимает Mailpit (http://localhost:8025). Без `SMTP_HOST` в разработке ссылка пишется в лог, в production — ошибка в лог без ссылки. Администратор из `create_admin` и аккаунты, созданные до миграции `09`, считаются подтверждёнными.
- **Access-токен** — JWT (`JWT_ALGORITHM`, по умолчанию HS256), подписанный `JWT_SECRET`, с `sub`, `role`, `iat`, `exp`, `jti`, `iss`, `aud`; живёт `ACCESS_TOKEN_MINUTES` (15 мин). При `ENVIRONMENT=production` без `JWT_SECRET` backend не стартует; в разработке без него берётся случайный секрет процесса (входы сбрасываются при перезапуске). Docker Compose требует секрет всегда.
- **Refresh-токен** — случайная строка в cookie `refresh_token` (`HttpOnly; SameSite=Strict; Path=/api/v1/auth`, `Secure` по `COOKIE_SECURE`), живёт `REFRESH_TOKEN_DAYS` (7 дней). В `refresh_tokens` хранится только SHA-256. Каждый `/auth/refresh` отзывает токен и выдаёт новый в той же семье (`family_id`); повторно пришедший отозванный токен отзывает всю семью. Отозванные строки хранятся до истечения срока, чтобы повтор можно было распознать.
- **Перебор паролей**: после `LOGIN_MAX_ATTEMPTS` (5) неудач подряд аккаунт блокируется на `LOGIN_LOCK_MINUTES` (15 мин) — `423`; счётчик и `locked_until` в таблице `users`. Плюс лимит `AUTH_RATE_LIMIT_PER_MINUTE` (20) запросов в минуту с одного IP на все `/auth/*` — `429`; этот счётчик в памяти процесса (TODO: Redis для нескольких экземпляров). За reverse proxy запускайте uvicorn с `--proxy-headers --forwarded-allow-ips=<адрес прокси>`, иначе все клиенты будут с одного IP.
- **CORS** с `allow_credentials=True` и списком адресов из `CORS_ORIGINS` (по умолчанию `http://localhost:3000`): фронтенд шлёт запросы `/auth/*` с `credentials: 'include'`. Значение `*` с cookie браузеры не принимают, поэтому backend с ним не стартует.
- **Аналитика регистраций**: необязательные поля профиля (согласие, год рождения, город, источник, язык, UTM-метки, домен реферера, тип устройства) — см. [docs/API.md](../docs/API.md#авторизация). Год рождения и город хранятся только при `analytics_consent=true` (ограничение `ck_users_demographics_consent`).
- **Роль и признак удаления** берутся из БД при каждом запросе (`role` в токене — только для клиента): смена роли или удаление пользователя действуют сразу.
- При регистрации роль всегда `parishioner`; лишние поля (`role`, `is_deleted`, ...) — `422`. Роль меняет администратор: `PATCH /api/v1/users/{user_id}/role`.
- **Логи**: только user_id и результат (`login ok`, `login failed`, `login locked`, `refresh token reuse`) с request id; пароли, хеши, токены и email не пишутся (исключение — ссылка подтверждения в разработке без `SMTP_HOST`).

Новые колонки и таблицы есть в `docs/church_db_init.sql`. Таблицы backend создаёт при старте, но колонки в уже существующие таблицы не добавляет. Старую базу нужно мигрировать — по порядку `analytics/sql/04_user_sessions_schema.sql`, `05_users_registration_profile.sql` (если база старше PR #10), `06_appointment_metrics.sql`, `07_auth_accounts.sql`, `08_appointment_slots.sql` и `09_email_verification.sql` (команда — в разделе «Если база уже существует» корневого README) — или пересоздать: удалить `backend/church_dev.db` или выполнить `docker compose --env-file deploy/.env -f deploy/docker-compose.yml down -v`.

Защита эндпоинтов:
```python
from ..core.security import get_optional_user, require_role

@router.patch("/{order_id}/status")
def change(order_id: uuid.UUID, user: User = Depends(require_role("admin", "priest"))): ...

@router.post("")
def create(..., user: User | None = Depends(get_optional_user)): ...  # гость -> None
```
Без токена или с недействительным токеном — `401`, с неподходящей ролью — `403`. `get_optional_user` пропускает запрос без токена, но присланный плохой токен — тоже `401`.

Администратор создаётся только командой на сервере (через API — никогда; демо-администратор из раздела ниже есть только в разработке); пароль спрашивается дважды через `getpass`:
```bash
python -m backend.app.create_admin --email admin@example.com --username admin
docker compose --env-file deploy/.env -f deploy/docker-compose.yml exec backend_api python -m backend.app.create_admin --email admin@example.com --username admin
```

### Демо-аккаунты (только разработка)
Чтобы на новой базе сразу было что показать, бэкенд при старте создаёт недостающие демо-аккаунты (`app/demo.py`). Это происходит, когда `SEED_ON_STARTUP` включён и `ENVIRONMENT` не `production`: пароль общий и опубликован здесь, поэтому в production их нет. Email у всех подтверждён, пароль `Demo-Church-2026`:

| Email | Роль | Зачем |
|---|---|---|
| `admin@example.com` | admin | дашборд аналитики, смена ролей и статусов заказов |
| `ioann@example.com` | priest | Иоанн Петров: свободные слоты на 7 дней вперёд (10:00–13:00 по Москве), одна заявка ждёт ответа |
| `anna@example.com` | parishioner | Анна Иванова: заявка к отцу Иоанну, второй участник группового чата |

Аккаунт не создаётся, если его email или имя пользователя уже заняты. Когда у отца Иоанна не остаётся слотов в будущем, при следующем старте открывается новая неделя. Нового прихожанина для проверки подтверждения email регистрируйте сами (например, `toma@example.com`): письмо придёт в Mailpit.

## ИИ-консультант: провайдеры
`CHAT_PROVIDER=openrouter` (по умолчанию) или `hive`. У обоих одинаковые формат ответа, перебор моделей из списка (`OPENROUTER_MODEL` / `HIVE_MODEL`, через запятую) и тексты ошибок; различается только запрос к сервису (`app/api/chat.py`, `app/services/hive.py`). Без ключа выбранного провайдера чат работает в демо-режиме. Переменные описаны в [deploy/.env.example](../deploy/.env.example) и [docs/API.md](../docs/API.md).

## Роли пользователей и варианты использования
| Роль | Действия в системе |
|---|---|
| **Гость** | просматривает каталог лавки и трансляции, регистрируется, входит |
| **Прихожанин** | всё, что гость; подаёт записки, оформляет пожертвования, записывается к священнику, консультируется с ИИ, пользуется личным кабинетом |
| **Священник** | просматривает записи на приём, подтверждает или отклоняет их, отмечает записки помянутыми |
| **Администратор** | управляет товарами лавки и пользователями, просматривает аналитику DWH |
| **Платёжная система, ИИ-сервис (OpenRouter или The Hive)** | внешние системы, к которым обращается приложение |

![Диаграмма вариантов использования](use-case-diagram.png)

Исходник диаграммы (draw.io): [use-case-diagram.drawio](use-case-diagram.drawio)

## Схема БД (ER-диаграмма)
DDL: [docs/church_db_init.sql](../docs/church_db_init.sql)

```mermaid
erDiagram
    users ||--o{ treby_orders : "подаёт"
    users ||--o{ donations : "жертвует"
    users ||--o{ appointments : "записывается (parishioner_id)"
    users ||--o{ appointments : "принимает (priest_id)"
    users ||--o{ appointment_slots : "открывает (priest_id)"
    users ||--o{ chats : "ведёт (parishioner_id)"
    users ||--o{ chats : "консультирует (priest_id)"
    users ||--o{ messages : "отправляет"
    users ||--o{ refresh_tokens : "сессии входа"
    chats ||--o{ messages : "содержит"

    users {
        uuid user_id PK
        varchar username UK
        varchar email UK
        text password_hash
        varchar first_name
        varchar last_name
        varchar phone_number UK
        varchar role "parishioner | priest | admin"
        timestamptz created_at
        timestamptz last_seen
        boolean is_deleted
        timestamptz email_verified_at "NULL до подтверждения"
        boolean analytics_consent
        smallint birth_year "только с согласием"
        varchar city "только с согласием"
        varchar acquisition_source "friends | search | social | parish | other"
        varchar preferred_language "ru | en | be"
        varchar utm_source
        varchar utm_medium
        varchar utm_campaign
        varchar referrer_domain
        varchar device_type "mobile | tablet | desktop"
    }
    refresh_tokens {
        varchar token_hash PK "SHA-256"
        uuid user_id FK
        timestamptz created_at
        timestamptz expires_at
    }
    items {
        uuid item_id PK
        varchar title
        text description
        varchar category "candle | icon | prosphora | incense | cross | literature"
        numeric price
        int stock_quantity
        varchar image_url
        boolean is_available
        timestamptz created_at
    }
    treby_orders {
        uuid order_id PK
        uuid user_id FK
        varchar treba_type "health | repose | sorokoust | moleben | blessing"
        text_array commemoration_names
        numeric donation_amount
        varchar status "submitted | accepted | completed | cancelled"
        timestamptz created_at
    }
    donations {
        uuid donation_id PK
        uuid user_id FK
        numeric amount
        varchar currency
        varchar target_fund "general | temple_restoration | choir | charity | minecraft_church"
        varchar payment_status "pending | completed | failed"
        int minecraft_blocks_awarded
        varchar transaction_reference UK
        timestamptz created_at
    }
    appointments {
        uuid appointment_id PK
        uuid parishioner_id FK
        uuid priest_id FK
        timestamptz scheduled_at
        varchar appointment_type "confession | pastoral_talk | baptism_counseling"
        varchar status "requested | approved | rejected | completed"
        text notes
        uuid idempotency_key "UK (parishioner_id, idempotency_key)"
        timestamptz created_at
    }
    appointment_slots {
        uuid slot_id PK
        uuid priest_id FK
        timestamptz scheduled_at "UK (priest_id, scheduled_at)"
        timestamptz created_at
    }
    chats {
        uuid chat_id PK
        uuid parishioner_id FK
        uuid priest_id FK
        varchar topic
        boolean is_ai_assistant
        boolean is_closed
        timestamptz created_at
    }
    messages {
        uuid message_id PK
        uuid chat_id FK
        uuid sender_id FK
        text text_content
        boolean is_read
        timestamptz sent_at
    }
```

Таблица `items` не связана внешними ключами: заказы товаров в текущей версии не оформляются.

## API
Полное описание эндпоинтов и JSON-контрактов: [docs/API.md](../docs/API.md). Интерактивная документация доступна в Swagger UI: `/docs`.

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/health` | проверка работоспособности |
| POST | `/api/v1/auth/register`, `/api/v1/auth/login` | регистрация и вход (JWT + refresh-cookie) |
| POST | `/api/v1/auth/refresh`, `/api/v1/auth/logout` | новый access-токен по cookie; выход |
| GET, PATCH | `/api/v1/auth/me` | профиль текущего пользователя: чтение и изменение (любая роль) |
| POST | `/api/v1/auth/change-password` | смена пароля (любая роль) |
| POST | `/api/v1/auth/verify-email`, `/api/v1/auth/resend-verification` | подтверждение email и повторное письмо |
| PATCH | `/api/v1/users/{user_id}/role` | смена роли (admin) |
| GET | `/api/v1/items`, `/api/v1/items/categories`, `/api/v1/items/{item_id}` | каталог лавки, фильтры и сортировка |
| GET | `/api/v1/search` | поиск по каталогу с фильтрами, сортировкой и страницами |
| POST | `/api/v1/orders` | заказ (и гостю) |
| GET, PATCH | `/api/v1/orders/{order_id}`, `/api/v1/orders/{order_id}/status` | отслеживание заказа; смена статуса (admin, priest) |
| POST | `/api/v1/donations` | пожертвование |
| GET | `/api/v1/priests` | список священников |
| GET, POST | `/api/v1/appointments/slots` | слоты священника |
| DELETE | `/api/v1/appointments/slots/{slot_id}` | закрыть слот |
| GET, POST | `/api/v1/appointments` | записи к священнику |
| PATCH | `/api/v1/appointments/{appointment_id}` | смена статуса записи |
| POST | `/api/v1/chats/messages` | сообщение ИИ-консультанту |
| WebSocket | `/ws/group` | групповой чат (первым кадром — access-токен) |
| GET | `/api/v1/analytics/appointments/summary` | отчёт по записи (admin) |

## Команда
Константин Ващеня (Team Lead), Соболевский Евгений (Backend), Цыро Тамара (Frontend), Нарель Антон (QA).

### Booking deployment

For existing PostgreSQL databases, run analytics/sql/04_user_sessions_schema.sql,
05_users_registration_profile.sql (if needed), 06_appointment_metrics.sql, 07_auth_accounts.sql,
08_appointment_slots.sql and 09_email_verification.sql in order with psql -v ON_ERROR_STOP=1
(08 also converts a database that ran the earlier 07_booking.sql draft). Never rerun the destructive initial schema.
After the writer starts, run SELECT appointment_metrics.enable() once.
Register two accounts, assign one priest via the administrator role endpoint, open tomorrow's
slot in /cabinet/appointments and book at /appointments from the other account.
