# Развёртывание CyberChurch

## 1. Требования
Linux, macOS или Windows с Docker Desktop и Docker Compose v2; для локальной разработки — Python 3.12 и Node.js 20. Требуются свободные порты **3000**, **8080**, **8000**, **5432**, интернет для скачивания образов. Рекомендуется не менее 4 ГБ свободной оперативной памяти.

## 2. Расположение исходников
Compose lives in deploy/ and uses the repository root as the build context.

```bash
git clone https://github.com/draste528/online-church.git
cd online-church
git checkout dev
```

## 3. Переменные окружения
Create deploy/.env once. Keep the signing secret stable across restarts.

```bash
test -e deploy/.env || (umask 077 && cp deploy/.env.example deploy/.env && python3 -c "import secrets; print('JWT_SECRET=' + secrets.token_urlsafe(48))" >> deploy/.env)
```

| Переменная | Назначение | Пример | Обязательность |
| --- | --- | --- | --- |
| `JWT_SECRET` | Подпись токенов | случайная строка ≥ 32 символов | Да |
| `CORS_ORIGINS` | Разрешённые адреса frontend | `http://localhost:3000` | Нет |
| `CHAT_PROVIDER` | Провайдер ИИ | `openrouter` | Нет |
| `OPENROUTER_API_KEY` | Ключ ИИ | пусто = демо | Нет |
| `COOKIE_SECURE` | HTTPS-only cookie | `true` | Нет |
| `VITE_API_URL` | Адрес backend для браузера | `http://localhost:8080` | Нет |
| `VITE_ANALYTICS_URL` | Аналитика для браузера | `http://localhost:8000` | Нет |

Полный список с комментариями — [deploy/.env.example](../deploy/.env.example), [frontend/.env.example](../frontend/.env.example).

## 4. Запуск и проверка
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build -d
docker compose --env-file deploy/.env -f deploy/docker-compose.yml ps
curl http://localhost:8080/health
```

Ожидается HTTP 200 и JSON с `status: "ok"`. Страница клиента — http://localhost:3000, Swagger основного API — http://localhost:8080/docs, аналитики — http://localhost:8000/docs.

Остановка: `docker compose --env-file deploy/.env -f deploy/docker-compose.yml down`. Пересборка: `docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build -d`. **Удаление данных:** `docker compose --env-file deploy/.env -f deploy/docker-compose.yml down -v` (включает удаление тома PostgreSQL — нельзя использовать без резервной копии).

## 5. Сервисы и порты
| Сервис | Образ / сборка | Порт внутри | Снаружи | Данные |
| --- | --- | --- | --- | --- |
| `postgres_dwh` | `postgres:16-alpine` | 5432 | 5432 | `postgres_church_data` |
| `backend_api` | `backend/Dockerfile` | 8080 | 8080 | PostgreSQL |
| `analytics_api` | `analytics/Dockerfile` | 8000 | 8000 | PostgreSQL |
| `frontend` | `frontend/Dockerfile` | 3000 | 3000 | — |

Backend подключается к PostgreSQL по имени сервиса `postgres_dwh`; frontend выполняет запросы **из браузера** по публичным адресам localhost/серверного IP, а не по именам Docker-сервисов.

## 6. Запуск определённого релиза
Используйте **существующий** тег (список в GitHub Releases или `git tag -l`):
```bash
git fetch --tags
git checkout <существующий-тег>
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build -d
```
Заранее собранные образы в текущем Compose не указаны: команда выше **собирает образы из исходников**. Не предполагайте, что тег `v0.2.0` уже опубликован, пока он не найден в репозитории. Порядок релизов будет дополнен в отчёте 6/5.

## 7. Диагностика
- **Порт занят:** `docker compose --env-file deploy/.env -f deploy/docker-compose.yml ps`, `netstat` / `lsof`; освободите порт или согласованно поменяйте проброс.
- **БД не готова:** `docker compose --env-file deploy/.env -f deploy/docker-compose.yml logs postgres_dwh`; дождитесь healthcheck.
- **JWT_SECRET not set:** проверьте `.env` рядом с текущим Compose.
- **Frontend не получает API:** в Network проверьте `VITE_API_URL` и `CORS_ORIGINS`; после изменения Vite-переменных пересоздайте frontend.
- **Устаревший образ:** `docker compose --env-file deploy/.env -f deploy/docker-compose.yml build --no-cache`; не удаляйте том с данными без причины.
- **Проблемы с авторизацией по локальной сети:** браузер может не передавать `Secure` cookie по HTTP с другого IP — для разработки используйте HTTPS или настройте `COOKIE_SECURE` осознанно.
- **Логи:** `docker compose --env-file deploy/.env -f deploy/docker-compose.yml logs -f backend_api` и `docker compose --env-file deploy/.env -f deploy/docker-compose.yml logs -f frontend`.

## Сетевое взаимодействие (Отчёт 4/4)
Если клиент и backend работают **на разных физических компьютерах**, Uvicorn должен слушать `0.0.0.0:8080`, а браузер клиента должен обращаться к LAN-IP компьютера сервера (например, `http://192.168.1.103:8080`). Настройте `VITE_API_URL` на клиентской машине и добавьте фактический origin клиента в `CORS_ORIGINS`. Откройте порт 8080 только в доверенной локальной сети. Проверка: `GET http://IP_СЕРВЕРА:8080/health`, затем в DevTools → Network у запроса `GET /api/v1/items` ожидается 200. Локальный `localhost` в браузере означает **компьютер пользователя**, не удалённый сервер.
