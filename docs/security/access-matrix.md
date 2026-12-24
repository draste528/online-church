# Матрица доступа

Строки — операции API (все маршруты бэкенда `backend/app/api`), столбцы — роли. Тесты:
`backend/tests/test_access_matrix.py` (по одному на клетку) и `backend/tests/test_auth_bypass.py` (обход авторизации).
Правило ответов: без входа — **401**, операция не для роли — **403**, неизвестный объект — **404**.
Тест `test_every_route_is_in_the_matrix` падает, если в API добавили маршрут, которого нет в таблице:
новая операция = новая строка здесь и в тесте.

| Операция | Аноним | parishioner | priest | admin | Тест |
|---|---|---|---|---|---|
| `GET /health` | да | да | да | да | `test_access_matrix[GET /health]` |
| `GET /api/v1/items`, `/items/categories`, `/items/{id}` | да | да | да | да | `test_access_matrix[GET /api/v1/items*]` |
| `POST /api/v1/orders` | да | да | да | да | `test_access_matrix[POST /api/v1/orders]` |
| `GET /api/v1/orders/{id}` | да, по UUID | да, по UUID | да, по UUID | да, по UUID | `test_access_matrix[GET …/orders/{id}]` |
| `PATCH /api/v1/orders/{id}/status` | 401 | 403 | да | да | `test_access_matrix[PATCH …/status]` |
| `POST /api/v1/donations` | да | да | да | да | `test_access_matrix[POST /api/v1/donations]` |
| `POST /api/v1/chats/messages` | да | да | да | да | `test_access_matrix[POST /api/v1/chats/messages]` |
| `POST /api/v1/auth/register`, `/login` | да | да | да | да | `test_access_matrix[POST …/register]`, `[POST …/login]` |
| `POST /api/v1/auth/verify-email` | да | да | да | да | `test_access_matrix[POST …/verify-email]`, `test_email_verification.py` |
| `POST /api/v1/auth/resend-verification` | 401 | да | да | да | `test_access_matrix[POST …/resend-verification]` |
| `POST /api/v1/auth/refresh`, `/logout` | по cookie | по cookie | по cookie | по cookie | `test_refresh_without_a_cookie_is_refused`, `test_logout_without_a_cookie_is_harmless`, `test_auth_bypass.py` §4 |
| `GET /api/v1/auth/me` | 401 | только свой | только свой | только свой | `test_access_matrix[GET …/me]` |
| `PATCH /api/v1/auth/me` | 401 | только свой | только свой | только свой | `test_access_matrix[PATCH …/me]`, `test_auth_bypass.py` §5 |
| `POST /api/v1/auth/change-password` | 401 | только свой | только свой | только свой | `test_access_matrix[POST …/change-password]` |
| `PATCH /api/v1/users/{id}/role` | 401 | 403 | 403 | да (не себе: 400) | `test_access_matrix[PATCH …/role]`, `test_auth_bypass.py` §6 |
| `GET /api/v1/analytics/appointments/summary` | 401 | 403 | 403 | да | `test_access_matrix[GET …/appointments/summary]` |
| `GET /api/v1/priests` | 401 | да | 403 | 403 | `test_access_matrix[GET …/priests]` |
| `GET /api/v1/appointments/slots` | 401 | да | да | 403 | `test_access_matrix[GET …/slots]` |
| `POST /api/v1/appointments/slots`, `DELETE …/slots/{id}` | 401 | 403 | только свои (чужой: 404) | 403 | `test_access_matrix[… /slots]`, `test_appointments.py` |
| `GET /api/v1/appointments` | 401 | только свои | только назначенные ему | 403 | `test_access_matrix[GET …/appointments]`, `test_appointments.py` |
| `POST /api/v1/appointments` | 401 | да, если email подтверждён | 403 | 403 | `test_access_matrix[POST …/appointments]` |
| `PATCH /api/v1/appointments/{id}` | 401 | 403 | только назначенные ему (чужая: 404) | 403 | `test_access_matrix[PATCH …/appointments/{id}]`, `test_appointments.py` |
| Остальные методы на этих адресах (`DELETE`, `PUT`, `GET /donations`…) | 405 | 405 | 405 | 405 | `test_other_http_methods_are_not_served` |

## Сервис аналитики (порт 8000)

Проверяет токен, выданный бэкендом (общий `JWT_SECRET`), тесты: `analytics/tests/test_access.py`. Роль берётся из токена:
снятие роли действует после его истечения (`ACCESS_TOKEN_MINUTES`).

| Операция | Аноним | parishioner | priest | admin |
|---|---|---|---|---|
| `GET /health`, `GET /api/v1/analytics/donations/summary` | да | да | да | да |
| `POST /api/v1/analytics/sessions` | да, с лимитом (429) | да | да | да |
| `GET /api/v1/analytics/summary`, `/funds-distribution`, `/orders/summary`, `/registrations/summary`, `/sessions/summary` | 401 | 403 | 403 | да |

## Что матрица не покрывает

- **Заказы и пожертвования доступны гостю по замыслу.** `GET /orders/{id}` открывает заказ любому, кто знает его UUID
  (контракт отслеживания, `docs/order-tracking.md`): имя покупателя в ответе не отдаётся.
- Записи к священнику: «Б читает и меняет запись А» проверяет `test_other_peoples_objects_are_hidden`
  в `backend/tests/test_appointments.py`.
