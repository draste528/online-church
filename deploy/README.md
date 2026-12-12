# Docker Compose после переноса в deploy/

Этот файл описывает запуск монорепозитория CyberChurch после переноса Compose в `deploy/`.

Запускайте команды **из корня репозитория**:

```bash
cp deploy/.env.example deploy/.env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Вставьте выведенную строку в `deploy/.env` как значение `JWT_SECRET`, не публикуйте секрет.

```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml up --build -d
docker compose --env-file deploy/.env -f deploy/docker-compose.yml ps
curl http://localhost:8080/health
```

Ожидается HTTP 200 и JSON с `status: "ok"`. Клиент — http://localhost:3000, Swagger — http://localhost:8080/docs.

Сервисная конфигурация сохраняет build-context в **корне репозитория** (`context: ..` относительно Compose в `deploy/`). Init-SQL подключается из `../docs/` и `../analytics/`. Backend и frontend используют прежние Dockerfile.

Остановка:
```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml down
```

Полная инструкция должна быть синхронизирована с `docs/deployment.md` из PR документации 5/5.