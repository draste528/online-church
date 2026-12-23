# База данных CyberChurch

## СУБД
Общая база в Docker — **PostgreSQL 16** (образ `postgres:16-alpine`). Для автономного запуска backend при отсутствии `DATABASE_URL` используется SQLite-файл `backend/church_dev.db`. SQLAlchemy ORM: `backend/app/models.py`, соединение: `backend/app/db.py`.

## Подключение
После `docker compose up -d postgres_dwh` подключиться можно командой:
```bash
docker compose exec postgres_dwh psql -U church_admin -d church_dwh
```
При запуске вне Docker используется `localhost:5432`; секреты задаются в окружении, не публикуются в репозитории.

## Схема и инициализация
- Исходные SQL-скрипты: `docs/church_db_init.sql`, `analytics/sql/01_init_dwh.sql` и последующие файлы аналитики.
- PostgreSQL применяет init-скрипты из Compose **только при первом создании пустого тома**.
- При запуске основного API `Base.metadata.create_all()` создаёт отсутствующие ORM-таблицы, но не изменяет существующие колонки — это **не полноценная система миграций**. Перед изменениями схемы требуется резервная копия и согласованный SQL-скрипт.
- Упрощённая [ER-схема](uml/schema.puml). Полная структура и ограничения — в SQL и ORM, диаграмма не заменяет их.

## Соглашения
Таблицы и поля — `snake_case`; первичные ключи `*_id`, внешние ключи одноимённые полю связанного объекта; уникальные и check-ограничения задаются в модели и SQL. Дату создания — `created_at`, статус — `status` или явно типизированное поле.

## Данные и резервирование
Том PostgreSQL: `postgres_church_data`. Удаление через `docker compose down -v` **безвозвратно очищает данные**. Резервная копия:
```bash
docker compose exec -T postgres_dwh pg_dump -U church_admin church_dwh > church-backup.sql
```
Файл резервной копии не добавляйте в Git.
