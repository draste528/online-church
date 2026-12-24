# Матрица трассируемости требований

Матрица связывает требования ([ТЗ](specification.md)) с задачами Jira, кодом и проверками. Ссылки ведут на действующие исходники. Номер Jira — связь с планом. Завершённость подтверждает колонка «Проверка»: тест, который запускает CI.

## Функциональные требования

| ID | Требование / сценарий | Jira | Код | Проверка |
| --- | --- | --- | --- | --- |
| FR-01 | Регистрация и вход, роли | SCRUM-30, SCRUM-31, BE-006 | [auth.py](../../backend/app/api/auth.py), [core/security.py](../../backend/app/core/security.py), [RegisterPage](../../frontend/src/pages/RegisterPage.tsx), [LoginPage](../../frontend/src/pages/LoginPage.tsx) | [test_auth.py](../../backend/tests/test_auth.py), [frontend auth tests](../../frontend/tests/auth.test.mjs) |
| FR-02 | Подтверждение email | BE-006 (требование курса) | [auth.py](../../backend/app/api/auth.py) `verify-email`, [services/mail.py](../../backend/app/services/mail.py), [VerifyEmailPage](../../frontend/src/pages/VerifyEmailPage.tsx) | [test_email_verification.py](../../backend/tests/test_email_verification.py) |
| FR-03 | Проверка ролей и доступа | SCRUM-32, TE-004 | [core/security.py](../../backend/app/core/security.py) `require_role`, [матрица доступа](../security/access-matrix.md) | [test_access_matrix.py](../../backend/tests/test_access_matrix.py), [test_auth_bypass.py](../../backend/tests/test_auth_bypass.py) |
| FR-04 | Каталог, поиск и фильтрация | SCRUM-12, 7/3 | [items.py](../../backend/app/api/items.py), [search.py](../../backend/app/api/search.py), [ShopPage](../../frontend/src/pages/ShopPage.tsx) | [test_shop.py](../../backend/tests/test_shop.py), [test_search.py](../../backend/tests/test_search.py) |
| FR-05 | Оформление и отслеживание заказа | SCRUM-27, SCRUM-28, SCRUM-29 | [orders.py](../../backend/app/api/orders.py), [OrderTrackingPage](../../frontend/src/pages/OrderTrackingPage.tsx) | [test_order_tracking.py](../../backend/tests/test_order_tracking.py) |
| FR-06 | Пожертвования (демо-оплата) | SCRUM-13 | [donations.py](../../backend/app/api/donations.py), [DonatePage](../../frontend/src/pages/DonatePage.tsx) | [test_donations.py](../../backend/tests/test_donations.py) |
| FR-07 | ИИ-консультант | SCRUM-15 | [chat.py](../../backend/app/api/chat.py), [ChatPage](../../frontend/src/pages/ChatPage.tsx) | [test_chat_endpoint.py](../../backend/tests/test_chat_endpoint.py), [test_chat_ai.py](../../backend/tests/test_chat_ai.py) |
| FR-08 | Групповой чат | Sprint 5, отчёт 5.4 | [group_chat.py](../../backend/app/api/group_chat.py), [GroupChatPage](../../frontend/src/pages/GroupChatPage.tsx) | [test_group_chat.py](../../backend/tests/test_group_chat.py) |
| FR-09 | Запись к священнику | SCRUM-24, SCRUM-37, BE-055 | [appointments.py](../../backend/app/api/appointments.py), [AppointmentsPage](../../frontend/src/pages/AppointmentsPage.tsx), [CabinetAppointmentsPage](../../frontend/src/pages/CabinetAppointmentsPage.tsx) | [test_appointments.py](../../backend/tests/test_appointments.py), [test_booking.py](../../backend/tests/test_booking.py) |
| FR-10 | Аналитика для администратора | SCRUM-33, SCRUM-40, SEC-01 / BE-051 | [analytics routes](../../analytics/src/api/routes/), [analytics/src/security.py](../../analytics/src/security.py), [appointment_analytics.py](../../backend/app/api/appointment_analytics.py), [AnalyticsDashboard](../../frontend/src/pages/AnalyticsDashboard.tsx) | [test_access.py](../../analytics/tests/test_access.py), [test_registrations_summary.py](../../analytics/tests/test_registrations_summary.py), [test_appointment_analytics.py](../../backend/tests/test_appointment_analytics.py) |
| FR-11 | Смена роли пользователя (администратор) | BE-006 | [users.py](../../backend/app/api/users.py), [create_admin.py](../../backend/app/create_admin.py) | [test_auth.py](../../backend/tests/test_auth.py), [test_access_matrix.py](../../backend/tests/test_access_matrix.py) |
| FR-12 | Демо-данные для показа | — | [demo.py](../../backend/app/demo.py) | [test_demo_data.py](../../backend/tests/test_demo_data.py) |

## Нефункциональные требования

| ID | Требование | Код / конфигурация | Проверка |
| --- | --- | --- | --- |
| NFR-01 | Документация API (Swagger / OpenAPI) | FastAPI `/docs`, [api/openapi.yaml](../../api/openapi.yaml), [API.md](../API.md) | [test_backend_api.py](../../backend/tests/test_backend_api.py) (коды ошибок в схеме) |
| NFR-02 | Журналирование без персональных данных | [logging_config.py](../../backend/app/logging_config.py) | [test_logging.py](../../backend/tests/test_logging.py), [test_hardening.py](../../backend/tests/test_hardening.py) |
| NFR-03 | Стиль и статический анализ (аналог Checkstyle / SonarLint) | [ruff.toml](../../ruff.toml), [sonar-project.properties](../../sonar-project.properties) | `ruff check` в [CI](../../.github/workflows/ci.yml) |
| NFR-04 | Безопасность по OWASP | [owasp-review.md](../security/owasp-review.md), [матрица доступа](../security/access-matrix.md) | [test_hardening.py](../../backend/tests/test_hardening.py), [test_auth_bypass.py](../../backend/tests/test_auth_bypass.py), `pip-audit` и `npm audit` в CI |
| NFR-05 | Развёртывание на другой машине (Docker) | [deploy/docker-compose.yml](../../deploy/docker-compose.yml), [deployment.md](../deployment.md) | ручная проверка по [README → Демо](../../README.md#демо) |
| NFR-06 | Интерфейс на трёх языках (ru, en, be) | [frontend/src/i18n](../../frontend/src/i18n/) | `npm run build` (типы сообщений общие для всех языков) |

Для нового сценария добавляйте строку и тест в том же PR.
