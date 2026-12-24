# Развёртывание CyberChurch

## 1. Требования
Linux, macOS или Windows с Docker Desktop и Docker Compose v2; для локальной разработки — Python 3.12 и Node.js 20. Требуются свободные порты **3000**, **8080**, **8000**, **5432**, интернет для скачивания образов. Рекомендуется не менее 4 ГБ свободной оперативной памяти.

## 2. Расположение исходников
Проект — единый репозиторий с папками `backend/`, `frontend/`, `analytics/`, `docs/`. Docker Compose лежит в **`deploy/docker-compose.yml`**, контекст сборки — корень репозитория. Корневой `compose.yaml` подключает его, поэтому запускать можно двумя равноценными способами (ниже).

```bash
git clone https://github.com/draste528/online-church.git
cd online-church
git checkout dev
```

## 3. Переменные окружения
Шаблон — [deploy/.env.example](../deploy/.env.example). **Не публикуйте реальные секреты**: `.env` в Git не попадает. Где лежит `.env`, зависит от способа запуска:

| Как запускаете | Где `.env` |
| --- | --- |
| из корня: `docker compose up --build -d` | `./.env` (корень) |
| из `deploy/`: `cd deploy && docker compose up --build -d` | `deploy/.env` |
| из корня с флагами: `docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build -d` | `deploy/.env` |

```bash
scripts/init-env.sh              # создаёт или дополняет .env в корне; для deploy/: scripts/init-env.sh deploy/.env
```
Скрипт копирует шаблон, если `.env` нет, генерирует `JWT_SECRET`, задаёт `POSTGRES_PASSWORD` и ничего не выводит на экран. Уже заданные значения не меняет.

| Переменная | Назначение | Пример | Обязательность |
| --- | --- | --- | --- |
| `JWT_SECRET` | Подпись токенов (общая для backend и analytics) | случайная строка ≥ 32 символов | Да |
| `POSTGRES_PASSWORD` | Пароль пользователя БД `church_admin` | случайная строка | Да |
| `CORS_ORIGINS` | Разрешённые адреса frontend | `http://localhost:3000` | Нет |
| `CHAT_PROVIDER` / `OPENROUTER_API_KEY` | Провайдер и ключ ИИ | пусто = демо-режим | Нет |
| `SMTP_HOST` / `SMTP_PORT` / … | Почтовый сервер | пусто = Mailpit | Нет |
| `COOKIE_SECURE` | Cookie сессии только по HTTPS | пусто = по `ENVIRONMENT` | Нет |
| `VITE_API_URL` / `VITE_ANALYTICS_URL` | Адреса API для браузера, встраиваются при сборке клиента | `http://localhost:8080` | Нет |

Том PostgreSQL хранит пароль, с которым был создан: для базы, созданной до появления `POSTGRES_PASSWORD`, укажите `church_secret`; новый пароль действует только с пустым томом. Полный список — [README](../README.md#переменные-окружения).

## 4. Запуск и проверка
```bash
docker compose up --build -d
docker compose ps                    # 5 контейнеров, postgres_dwh (healthy)
curl http://localhost:8080/health
```

Ожидается HTTP 200 и JSON с `status: "ok"`. Клиент — http://localhost:3000, Swagger основного API — http://localhost:8080/docs, аналитики — http://localhost:8000/docs (при `ENVIRONMENT=production` Swagger выключен), почтовый ящик Mailpit — http://localhost:8025. Сценарий проверки всех функций — раздел «Демо» в [README](../README.md#демо).

Остановка: `docker compose down`. Пересборка: `docker compose up --build -d`. **Удаление данных:** `docker compose down -v` (удаляет том PostgreSQL — нельзя использовать без резервной копии и на общей базе).

## 5. Сервисы и порты
| Сервис | Образ / сборка | Порт внутри | Снаружи | Данные |
| --- | --- | --- | --- | --- |
| `postgres_dwh` | `postgres:16-alpine` | 5432 | `127.0.0.1:5432` | `postgres_church_data` |
| `backend_api` | `backend/Dockerfile` | 8080 | 8080 | PostgreSQL |
| `analytics_api` | `analytics/Dockerfile` | 8000 | 8000 | PostgreSQL |
| `frontend` | `frontend/Dockerfile` (собранный сайт, заголовки безопасности) | 3000 | 3000 | — |
| `mailpit` | `axllent/mailpit` (тестовый почтовый ящик) | 1025, 8025 | 8025 | в памяти |

Backend подключается к PostgreSQL по имени сервиса `postgres_dwh`; frontend выполняет запросы **из браузера** по публичным адресам localhost/серверного IP, а не по именам Docker-сервисов. Имя проекта Compose — `online-church-project`: тома и контейнеры одни и те же при любом способе запуска.

## 6. Запуск определённого релиза
Используйте **существующий** тег (список в GitHub Releases или `git tag -l`):
```bash
git fetch --tags
git checkout <существующий-тег>
docker compose up --build -d
```
Заранее собранные образы в текущем Compose не указаны: команда выше **собирает образы из исходников**. Не предполагайте, что тег `v0.2.0` уже опубликован, пока он не найден в репозитории. Порядок релизов будет дополнен в отчёте 6/5.

## 7. Диагностика
- **Порт занят:** `docker compose ps`, `netstat` / `lsof`; освободите порт или согласованно поменяйте проброс.
- **БД не готова:** `docker compose logs postgres_dwh`; дождитесь healthcheck.
- **`JWT_SECRET` / `POSTGRES_PASSWORD` is not set:** `.env` лежит не там, откуда запускается Compose (таблица в разделе 3).
- **`The container name "/church_…" is already in use`:** остались контейнеры старого проекта (до переноса в `deploy/`): `docker compose -p online-church down`, затем снова `up`.
- **Порты не отвечают, хотя контейнеры работают:** проверьте VPN — его правила файрвола или маршруты могут перехватывать трафик к портам Docker.
- **Frontend не получает API:** в Network проверьте `VITE_API_URL` и `CORS_ORIGINS`; `VITE_*` встраиваются при сборке, после изменения — `docker compose up --build -d`.
- **Устаревший образ:** `docker compose build --no-cache`; не удаляйте том с данными без причины.
- **Проблемы с авторизацией по локальной сети:** браузер может не передавать `Secure` cookie по HTTP с другого IP — для разработки используйте HTTPS или настройте `COOKIE_SECURE` осознанно.
- **Логи:** `docker compose logs -f backend_api` и `docker compose logs -f frontend`.

## Сетевое взаимодействие (Отчёт 4/4)
Если клиент и backend работают **на разных физических компьютерах**, Uvicorn должен слушать `0.0.0.0:8080`, а браузер клиента должен обращаться к LAN-IP компьютера сервера (например, `http://192.168.1.103:8080`). Задайте `VITE_API_URL` (и `VITE_ANALYTICS_URL`) с IP сервера и пересоберите клиент, добавьте фактический origin клиента в `CORS_ORIGINS`, а для ссылки из письма — `FRONTEND_URL`. Откройте порт 8080 только в доверенной локальной сети. Проверка: `GET http://IP_СЕРВЕРА:8080/health`, затем в DevTools → Network у запроса `GET /api/v1/items` ожидается 200. Локальный `localhost` в браузере означает **компьютер пользователя**, не удалённый сервер.
