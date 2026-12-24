# Online Church

Документация проекта ведётся в **корневом каталоге [docs/](docs/README.md)** этого монорепозитория. [Техническое задание](docs/requirements/specification.md) · [Руководство пользователя](docs/user-guide.md) · [Как участвовать в разработке](CONTRIBUTING.md) · [Инструкция по развёртыванию](docs/deployment.md) · [OpenAPI](api/README.md) · [Архитектура C4](docs/c4/README.md).

Учебный веб-сервис онлайн-церкви: регистрация с подтверждением email и вход (JWT), церковная лавка с поиском, фильтрами и отслеживанием заказов, запись к священнику, групповой чат и ИИ-консультант, прощение грехов, молитвы и Библия, пожертвования (в долларах США, демо-оплата картой) и дашборд аналитики для администратора. Интерфейс на русском, английском и белорусском языках.

## Стек технологий
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Pydantic v2 (порт 8080)
- **Analytics:** Python, FastAPI, pandas (порт 8000)
- **Frontend:** TypeScript + React (Vite, порт 3000)
- **База данных:** PostgreSQL 16 (в Docker Compose); без Postgres backend использует локальный файл SQLite

## Команда проекта
- **Костя** — Team Lead (Архитектура, ревью, AI-интеграция)
- **Евгений** — Backend Developer (БД, SQLAlchemy, REST API)
- **Тамара** — Frontend Developer (UI, React-компоненты, API-интеграция)
- **Антон** — QA & Content (Seed-данные, документация, тестирование)

## Структура репозитория
- `/backend` — Исходный код API-сервера
- `/analytics` — Сервис аналитики (FastAPI, pandas), SQL-миграции и DAG для Airflow
- `/frontend` — Клиентская часть приложения
- `/docs` — Документация, Swagger-схемы, Postman-коллекции
- `/api` — OpenAPI-схема backend (`api/openapi.yaml`, генерируется из FastAPI)
- `/deploy` — Docker Compose и шаблон переменных `deploy/.env.example`

## Демо
Сценарий показа всех функций. Адреса: сайт http://localhost:3000, Swagger http://localhost:8080/docs, почтовый ящик Mailpit http://localhost:8025.

**Подготовка.** Один раз создайте `deploy/.env` (см. «Запуск»), затем из корня репозитория:
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml down -v       # только локально и если нужна чистая база: удаляет всех пользователей и заказы
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up -d --build
docker compose --env-file deploy/.env -f deploy/docker-compose.yml ps            # 5 контейнеров запущены, postgres_dwh (healthy)
```
Демо-аккаунты создаются сами (только вне production), email у них подтверждён, пароль у всех `Demo-Church-2026`:
`admin@example.com` — администратор, `ioann@example.com` — священник Иоанн Петров (слоты на неделю вперёд), `anna@example.com` — прихожанка Анна Иванова (одна заявка к священнику).

| # | Что показать | Где и что сделать | Что видно |
|---|---|---|---|
| 1 | Регистрация | `/register`: имя пользователя латиницей (`toma`), email `toma@example.com`, пароль от 10 символов с буквой и цифрой | неверное поле краснеет, кнопка зеленеет, когда всё верно; после регистрации — кабинет с пометкой «Подтвердите email» и кнопкой «Отправить письмо ещё раз» |
| 2 | Без подтверждения email нельзя записаться | `/appointments` → священник Иоанн Петров → завтрашний день → время → «Отправить заявку» | «Сначала подтвердите email…» (`403 EMAIL_NOT_VERIFIED`) |
| 3 | Подтверждение email | http://localhost:8025 → письмо «Подтвердите email» → ссылка | «Email подтверждён»; запись из п. 2 теперь проходит |
| 4 | Кабинет священника | выйти, войти как `ioann@example.com` → «Записи прихожан» (`/cabinet/appointments`) | заявки Анны и Томы: одну «Подтвердить», другую «Отклонить»; там же священник открывает и закрывает слоты |
| 5 | JWT и сессия | F12 → Network, фильтр `auth`, затем войти | `login`: в Response `access_token` (на jwt.io видны `sub`, `role`, `exp`, `aud`), в Cookies `refresh_token` с HttpOnly; при обновлении страницы — `refresh` |
| 6 | Права доступа | `/analytics` под Анной и под `admin@example.com` | у Анны доступа нет, у администратора — дашборд |
| 7 | Админ в Swagger | `/docs`: `POST /api/v1/auth/login` под администратором → скопировать `access_token` → *Authorize* → `PATCH /api/v1/users/{user_id}/role`, тело `{"role": "priest"}` | `200`; под Анной тот же запрос — `403`, без токена — `401`. Id пользователя: `docker compose --env-file deploy/.env -f deploy/docker-compose.yml exec postgres_dwh psql -U church_admin -d church_dwh -c "SELECT user_id, email, role FROM users;"` |
| 8 | Поиск и фильтры | `/shop`: строка поиска, категории, сортировка. Swagger: `GET /api/v1/search`, `q=свеча` | `total: 2`; с `min_price=2` — `1`; `min_price` больше `max_price` — `422` с объяснением |
| 9 | Заказ и его статус | `/shop` → «В корзину» → «Оформить заказ» → `/orders/<номер>`; администратор в Swagger: `PATCH /api/v1/orders/{order_id}/status`, `{"status": "assembling"}` | покупатель видит новый статус; `completed` сразу после `accepted` — `409` (порядок `accepted → assembling → ready → completed`) |
| 10 | Групповой чат | обычное окно — Анна, приватное окно — Тома, в обоих `/group-chat` | сообщения появляются у второго участника сразу; без входа страница не открывается; F12 → Network → WS: первым кадром уходит токен |
| 11 | ИИ-консультант | `/chat` | без `OPENROUTER_API_KEY` в `deploy/.env` отвечает демо-режим |
| 12 | Swagger | `/docs` → любой эндпоинт → *Try it out* → *Execute* | ответ под кнопкой в блоке *Server response*; у каждого эндпоинта описаны коды ошибок |
| 13 | Логи | `docker compose --env-file deploy/.env -f deploy/docker-compose.yml logs -f backend_api` | одна строка на запрос с `[request-id]` (тот же id в заголовке ответа `X-Request-ID`); паролей, токенов и email в логе нет |
| 14 | Тесты и стиль кода | см. «Проверки (как в CI)» | `ruff`: `All checks passed!`; `pytest`: все тесты зелёные (PostgreSQL-тесты пропускаются без `APPOINTMENTS_TEST_DATABASE_URL`) |

Повторить регистрацию Томы: удалить её (`docker compose --env-file deploy/.env -f deploy/docker-compose.yml exec postgres_dwh psql -U church_admin -d church_dwh -c "DELETE FROM users WHERE email = 'toma@example.com';"`) или взять другой адрес. Письма Mailpit хранит в памяти: после перезапуска ящик пуст, письмо можно отправить снова кнопкой в кабинете.

## API
Полное описание запросов и ответов: [docs/API.md](docs/API.md). Интерактивная документация (Swagger UI) есть у каждого сервиса: http://localhost:8080/docs (backend) и http://localhost:8000/docs (analytics).

| Группа | Эндпоинты | Доступ |
|---|---|---|
| Система | `GET /health` (backend и analytics) | все |
| Авторизация | `POST /api/v1/auth/register`, `/verify-email`, `/resend-verification`, `/login`, `/refresh`, `/logout`, `/change-password`, `GET` и `PATCH /api/v1/auth/me` | все / вошедший пользователь |
| Пользователи | `PATCH /api/v1/users/{user_id}/role` | администратор |
| Лавка и поиск | `GET /api/v1/items`, `/items/categories`, `/items/{item_id}`, `GET /api/v1/search`, `POST /api/v1/orders` | все (заказ — и гостю) |
| Отслеживание заказов | `GET /api/v1/orders/{order_id}`; `PATCH /api/v1/orders/{order_id}/status` | все; смена статуса — администратор или священник |
| Запись к священнику | `GET /api/v1/priests`, `GET` и `POST /api/v1/appointments/slots`, `DELETE /api/v1/appointments/slots/{slot_id}`, `GET` и `POST /api/v1/appointments`, `PATCH /api/v1/appointments/{appointment_id}` | прихожанин и священник (администратору запись не нужна); слоты открывает священник; записаться — прихожанин с подтверждённым email |
| Пожертвования (демо-оплата) | `POST /api/v1/donations` | все |
| Чаты | `POST /api/v1/chats/messages` (ИИ-консультант), WebSocket `/ws/group` (групповой) | все; групповой — вошедший пользователь |
| Аналитика (analytics, :8000) | `GET /api/v1/analytics/donations/summary`, `POST /api/v1/analytics/sessions`; `GET /summary`, `/funds-distribution`, `/orders/summary`, `/registrations/summary`, `/sessions/summary` | первые два — все; отчёты — администратор |
| Аналитика записи (backend) | `GET /api/v1/analytics/appointments/summary` | администратор |

## Manual API checks

Import [the collection](docs/postman/online-church.postman_collection.json) and run it in order on
a disposable, freshly seeded PostgreSQL database with analytics/sql/04_user_sessions_schema.sql applied.
Use backend port 8080, analytics port 8000 and demo chat. The collection places orders and donations.
Keep the sold-out product fixture for API-033. Never reset a shared database for these checks.
See [HTTP replay](docs/postman/replay.md) and [historical worksheet](docs/manual_api_testing.xlsx).

## Запуск

### Всё сразу (Docker Compose)
Сначала задайте секрет для токенов входа — без него backend не запустится (Docker Compose сообщит об ошибке):
```bash
cp deploy/.env.example deploy/.env
python3 -c "import secrets; print('JWT_SECRET=' + secrets.token_urlsafe(48))" >> deploy/.env
python3 -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(24))" >> deploy/.env   # для уже созданной базы — POSTGRES_PASSWORD=church_secret
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build
```
Короче, как до переноса в `deploy/`: положите настройки в `.env` в корне (`cp deploy/.env.example .env` и та же строка с `JWT_SECRET`) и запускайте из корня `docker compose up --build` — корневой `compose.yaml` подключает `deploy/docker-compose.yml`. Это тот же проект: те же контейнеры и та же база.

| Сервис | Адрес |
|---|---|
| Frontend | http://localhost:3000 |
| Backend (Swagger: `/docs`) | http://localhost:8080 |
| Analytics (Swagger: `/docs`) | http://localhost:8000 |
| PostgreSQL | localhost:5432 (`church_admin` / `church_dwh`) |
| Mailpit (письма подтверждения email) | http://localhost:8025 |

На новой базе сразу есть демо-товары, демо-пожертвования и демо-аккаунты администратора, священника со слотами записи и прихожанки (пароль и список — в [backend/README.md](backend/README.md#демо-аккаунты-только-разработка); в production их нет).

Демо-пожертвования для статистики (`analytics/sql/03_seed_demo_donations.sql`) загружаются при **первом** старте пустой базы. Если том с базой уже существует, загрузите их вручную (команду можно запускать повторно, дубликатов не будет):
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml exec -T postgres_dwh psql -U church_admin -d church_dwh < analytics/sql/03_seed_demo_donations.sql
```

### Если база уже существует (пожертвования теперь в долларах)
Раньше пожертвования хранились с валютой `RUB`, теперь это `USD`: статистика и форма считают только `USD`, поэтому старые строки с `currency = 'RUB'` в статистику **не попадут**. Есть два варианта.

1. Начать с чистой базы (потеряются все данные, демо-пожертвования загрузятся заново в долларах):
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml down -v && docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build
```
2. Сохранить данные и пересчитать только метку валюты (суммы останутся прежними, это просто «доллары»):
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml exec -T postgres_dwh psql -U church_admin -d church_dwh -c "UPDATE donations SET currency='USD' WHERE currency='RUB';"
```
Таблицы лавки (`shop_orders`, `shop_order_lines`) backend создаёт сам при старте; в совсем новой базе их создаёт `docs/church_db_init.sql`. Если том с базой старый, а каталог `items` пуст, демо-товары добавятся автоматически.

Новые колонки в существующие таблицы backend не добавляет. Если база создана до авторизации, записи к священнику и подтверждения email, выполните миграции по порядку (каждую можно запускать повторно) или, если база локальная и данные не нужны, начните с чистой (`docker compose --env-file deploy/.env -f deploy/docker-compose.yml down -v`):
```bash
for f in 06_appointment_metrics 07_auth_accounts 08_appointment_slots 09_email_verification; do
  docker compose --env-file deploy/.env -f deploy/docker-compose.yml exec -T postgres_dwh psql -v ON_ERROR_STOP=1 -U church_admin -d church_dwh < analytics/sql/$f.sql
done
```

### По отдельности (без docker)
```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt -r analytics/requirements.txt
export JWT_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
.venv/bin/uvicorn backend.app.main:app --port 8080          # без DATABASE_URL создаёт backend/church_dev.db (SQLite)
PYTHONPATH=. .venv/bin/uvicorn analytics.src.api.main:app --port 8000   # нужен PostgreSQL: docker compose --env-file deploy/.env -f deploy/docker-compose.yml up postgres_dwh, POSTGRES_HOST=localhost
cd frontend && npm install && npm run dev                    # http://localhost:3000
```

### Переменные окружения
Шаблоны: [deploy/.env.example](deploy/.env.example) (backend, analytics, Docker Compose) и [frontend/.env.example](frontend/.env.example). Реальные `.env` в git не попадают.

| Переменная | Где | По умолчанию | Назначение |
|---|---|---|---|
| `CHAT_PROVIDER` | backend | `openrouter` | какой ИИ-сервис отвечает в чате: `openrouter` или `hive` |
| `OPENROUTER_API_KEY` | backend | пусто | ключ ИИ-консультанта; без ключа выбранного провайдера чат работает в демо-режиме |
| `OPENROUTER_MODEL` | backend | `deepseek/deepseek-chat` | модель OpenRouter (можно несколько через запятую: следующая используется при перегрузке) |
| `HIVE_API_KEY` / `HIVE_MODEL` | backend | пусто / `deepseek-ai/deepseek-v4.1-flash` | The Hive (при `CHAT_PROVIDER=hive`); остальные `HIVE_*` см. в [deploy/.env.example](deploy/.env.example) |
| `SEED_ON_STARTUP` | backend | `true` | заполнить пустой каталог лавки демо-товарами при старте; вне production ещё и создать демо-аккаунты и слоты записи |
| `ENVIRONMENT` | backend | `development` | `production` — без `JWT_SECRET` не стартует, cookie по умолчанию `Secure` |
| `JWT_SECRET` | backend, analytics | **нет, обязательна** (в compose) | секрет подписи токенов входа, не короче 32 символов; в production без него backend не стартует. Отчёты analytics проверяют им токен администратора, без него отвечают `503` |
| `JWT_ALGORITHM` | backend, analytics | `HS256` | `HS256` / `HS384` / `HS512` |
| `ACCESS_TOKEN_MINUTES` | backend | `15` | срок жизни access-токена в минутах |
| `REFRESH_TOKEN_DAYS` | backend | `7` | срок жизни refresh-токена (cookie `refresh_token`) в днях |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_LOCK_MINUTES` | backend | `5` / `15` | неудачных входов подряд до блокировки аккаунта (`423`) и её длительность |
| `AUTH_RATE_LIMIT_PER_MINUTE` | backend | `20` | запросов к `/api/v1/auth/*` с одного IP в минуту (`429`) |
| `WRITE_RATE_LIMIT_PER_MINUTE` | backend | `30` | заказов, пожертвований и сообщений ИИ-консультанту с одного IP в минуту, каждое считается отдельно (`429`) |
| `POSTGRES_PASSWORD` | Docker Compose | **нет, обязательна** | пароль пользователя БД `church_admin`; том хранит пароль, с которым создан: для старой базы — `church_secret`, новый пароль — только с пустым томом (`down -v`) |
| `PASSWORD_MIN_LENGTH` | backend | `10` | минимальная длина пароля (максимум 128) |
| `COOKIE_SECURE` | backend | `false` (в production `true`) | cookie сессии только по HTTPS |
| `FRONTEND_URL` | backend | `http://localhost:3000` | адрес сайта в ссылке из письма |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | backend | пусто / `587` / … (в docker compose: `mailpit` / `1025`) | почтовый сервер для писем подтверждения email (`587` — STARTTLS, `465` — TLS). В docker compose по умолчанию письма принимает Mailpit: любой адрес, ничего не уходит наружу, ящик на http://localhost:8025. Без Docker и без `SMTP_HOST` письма не уходят, а в разработке ссылка пишется в лог |
| `DATABASE_URL` | backend | локальный SQLite | строка подключения к БД (в compose — Postgres) |
| `LOG_LEVEL` | backend, analytics | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `CORS_ORIGINS` | backend, analytics | backend: `http://localhost:3000`, analytics: `*` | разрешённые адреса браузера через запятую; backend не принимает `*` (вход использует cookie) |
| `POSTGRES_HOST` / `PORT` / `USER` / `PASSWORD` / `DB` | analytics | `postgres_dwh`, `5432`, … | подключение к БД |
| `SESSIONS_RATE_LIMIT_PER_MINUTE` | analytics | `30` | анонимных `POST /api/v1/analytics/sessions` с одного IP в минуту (`429`) |
| `ANALYTICS_TIMEZONE` | analytics | `Europe/Moscow` | часовой пояс для распределения пожертвований по часам |
| `VITE_API_URL` | frontend | `http://localhost:8080` | адрес backend (его открывает браузер, поэтому `localhost`, а не имя сервиса docker) |
| `VITE_ANALYTICS_URL` | frontend | `http://localhost:8000` | адрес analytics |

Переменные `VITE_*` читаются при старте dev-сервера: после изменения перезапустите `npm run dev`. В Docker клиент собирается заранее (`npm run build`, отдаётся с заголовками безопасности), поэтому `VITE_*` встраиваются при сборке: после изменения нужен `docker compose up --build`.

### Логи
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml logs -f backend_api analytics_api          # потоком
docker compose --env-file deploy/.env -f deploy/docker-compose.yml logs --tail 100 backend_api                # последние строки
LOG_LEVEL=DEBUG docker compose --env-file deploy/.env -f deploy/docker-compose.yml up -d backend_api          # подробнее (в том числе вызовы OpenRouter / The Hive)
```
Формат строки: `время уровень модуль [request-id] сообщение`. Каждый запрос пишет одну строку `GET /path -> 200 in 3.1 ms`, а ответ содержит заголовок `X-Request-ID` с тем же идентификатором, по нему легко найти все строки одного запроса. При старте backend и analytics печатают версию, режим чата, источник настроек и доступность БД. В логи никогда не попадают ключи ИИ-сервисов, номера карт, CVC и тексты сообщений пользователей (только их длина).

В режиме разработки (`npm run dev`) frontend пишет в консоль браузера `[api] ... failed`, а на странице лавки показывает пометку «Backend offline», если вместо данных API показаны локальные. Заказ при этом оформить нельзя: он идёт в API.

### Проверки (как в CI)
```bash
ruff check analytics/src analytics/tests backend/app backend/tests
PYTHONPATH=. pytest -v analytics/tests backend/tests
cd frontend && npm run build
```
Стиль кода Python проверяет `ruff` (правила в [ruff.toml](ruff.toml)) — это аналог Checkstyle, который работает только с Java. Для SonarLint поставьте в IDE расширение «SonarQube for IDE»; полный анализ запускает `sonar-scanner` с настройками из [sonar-project.properties](sonar-project.properties) (нужны свой сервер SonarQube или SonarCloud и токен, в CI он пока не подключён).
