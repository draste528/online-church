# Документация проекта CyberChurch

Главное оглавление технической и проектной документации единого репозитория. Все изменения — через Pull Request; [правила участия](../CONTRIBUTING.md).

## Начало работы
| Документ | Содержание |
| --- | --- |
| [README проекта](../README.md) | Описание, быстрый старт и сценарий «Демо» |
| [Техническое задание](requirements/specification.md) | Цели, роли, функциональные и нефункциональные требования, приёмка |
| [Руководство пользователя](user-guide.md) | Как пользоваться сайтом: гость, прихожанин, священник, администратор |
| [README backend](../backend/README.md) | Работа с FastAPI, БД и тестами |
| [README frontend](../frontend/README.md) | React, запуск, сборка и маршруты |
| [Развёртывание](deployment.md) | Настройка окружения, Compose, сеть, диагностика |
| [Правила разработки](../CONTRIBUTING.md) | Jira, ветки, коммиты, PR, Definition of Done |

## Архитектура и БД
| Документ | Содержание |
| --- | --- |
| [ADR-0001](adr/ADR-0001-technology-stack.md) | Выбор технического стека и версии |
| [ADR-0002](adr/ADR-0002-modular-backend.md) | Предложенная модульная архитектура backend |
| [ADR-0003](adr/ADR-0003-auth-sessions-email.md) | Вход, сессии и подтверждение email |
| [ADR-0004](adr/ADR-0004-priest-appointments.md) | Запись к священнику: слоты, идемпотентность, блокировки |
| [C4](c4/README.md) | Архитектура: контекст и контейнеры, исходники .puml |
| [ER-схема](uml/schema.puml) ([SVG](uml/schema.svg)) | Упрощённая логическая модель БД |
| [Варианты использования](uml/use-cases.puml) ([SVG](uml/use-cases.svg)) | Роли и их действия |
| [Последовательность записи](uml/booking-sequence.puml) ([SVG](uml/booking-sequence.svg)) | Регистрация → подтверждение email → запись к священнику |
| [База данных](database.md) | PostgreSQL/SQLite, SQL, инициализация и резервирование |
| [Матрица трассируемости](requirements/traceability.md) | Требования, Jira, код, тесты |

## API и реализация
| Документ | Содержание |
| --- | --- |
| [API спецификация](../api/openapi.yaml) | Хранимый API-контракт; сверять с `/openapi.json` |
| [Порядок обновления контракта](../api/README.md) | Экспорт Swagger без ручного редактирования |
| [API-гайд](API.md) | Описание имеющихся эндпоинтов |
| [Авторизация](auth/README.md) | Экранные примеры регистрации, входа и кабинета |
| [Заказы](order-tracking.md) | Маршруты и пользовательский сценарий заказа |
| [Аналитика регистраций](registration-analytics.md) | Показатели аудитории |
| [Аналитика записей](appointment-analytics.md) | Показатели записей к священнику |
| [Проверка по OWASP](security/owasp-review.md) | Замечания и их статус после исправлений |
| [Матрица доступа](security/access-matrix.md) | Кто какую операцию API может вызвать |

## Ранее созданные проектные материалы
| Файл | Содержание |
| --- | --- |
| [Скрипт инициализации БД](church_db_init.sql) | DDL таблиц |
| [Scrum-meeting 05](Scrum-meeting-05-online-church.docx) | Протокол встречи |
| [Sprint 2 Review](Sprint-2-Review-Retrospective-online-church.docx) | Итоги спринта |
| [Sprint 3 BackLog](Otchet-3-S1-Sprint-3-BackLog.docx) | Бэклог |
| [Тестовые случаи backend](backend_test_cases.xlsx) | Проверки API |
| [Тестовые случаи чата](chat_test_cases.xlsx) | Проверки чата |
| [Чек-лист безопасности](security_checklist.xlsx) | Набор проверок |
| [Расхождения документации и кода](doc_code_discrepancies.xlsx) | Замечания по синхронизации |
| [Метрики Sprint 2](%D0%9C%D0%B5%D1%82%D1%80%D0%B8%D0%BA%D0%B8%D0%9A%D0%BE%D0%BC%D0%B0%D0%BD%D0%B4%D1%8B-FAHHHHH-2025-sprint-2.xlsx) | Метрики команды |
| [Метрики Sprint 3](%D0%9C%D0%B5%D1%82%D1%80%D0%B8%D0%BA%D0%B8%D0%9A%D0%BE%D0%BC%D0%B0%D0%BD%D0%B4%D1%8B-FAHHHHH-2025-sprint-3.xlsx) | Метрики команды |

## Документы, остающиеся во внешнем хранилище
Устав проекта, планы управления, реестр рисков и Word-версии отчётов ведутся в общем хранилище команды. **Точный URL командной папки отсутствует в репозитории, поэтому вместо выдуманной ссылки здесь потребуется добавить проверенный URL**. Преподавателю должен быть предоставлен доступ на редактирование.

## Статус заданий 4–5
- **Docker:** [Dockerfile backend](../backend/Dockerfile), [Dockerfile frontend](../frontend/Dockerfile), [Compose](../deploy/docker-compose.yml) (запуск из корня через [compose.yaml](../compose.yaml) или из `deploy/`), [пример окружения](../deploy/.env.example). Проверяемый endpoint — `GET /health`. Проверено развёртывание на другой машине.
- **ADR-0002:** [на согласовании](adr/ADR-0002-modular-backend.md).
- **C4 L1/L2:** [исходники и SVG](c4/README.md), обновлены 24.12.2026 (почтовый сервер, роли).
- **ADR-0003, ADR-0004:** приняты.
- **UML:** ER-схема, варианты использования, последовательность записи — исходники и SVG в [uml/](uml/).
- **ТЗ и руководство пользователя:** [ТЗ](requirements/specification.md), [руководство](user-guide.md).
- **Трассируемость:** [матрица](requirements/traceability.md) FR-01…FR-12 и NFR-01…NFR-06 с тестами.
- **OWASP:** [повторная проверка](security/owasp-review.md#10-повторная-проверка-после-исправлений): открыто одно низкое замечание (SEC-12); Trivy, Gitleaks и ZAP запускаются на машине с Docker.
- **План релизов и CHANGELOG:** будет дополнен в отчёте 6/5 по фактическим тегам и выпускам.
