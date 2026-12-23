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
| `POST /api/v1/donations` | да | да | да | да | `test_access_matrix[POST /api/v1/donations]` |
| `POST /api/v1/chats/messages` | да | да | да | да | `test_access_matrix[POST /api/v1/chats/messages]` |
| `POST /api/v1/auth/register`, `/login` | да | да | да | да | `test_access_matrix[POST …/register]`, `[POST …/login]` |
| `POST /api/v1/auth/refresh`, `/logout` | по cookie | по cookie | по cookie | по cookie | `test_refresh_without_a_cookie_is_refused`, `test_logout_without_a_cookie_is_harmless`, `test_auth_bypass.py` §4 |
| `GET /api/v1/auth/me` | 401 | только свой | только свой | только свой | `test_access_matrix[GET …/me]` |
| `PATCH /api/v1/auth/me` | 401 | только свой | только свой | только свой | `test_access_matrix[PATCH …/me]`, `test_auth_bypass.py` §5 |
| `POST /api/v1/auth/change-password` | 401 | только свой | только свой | только свой | `test_access_matrix[POST …/change-password]` |
| `PATCH /api/v1/users/{id}/role` | 401 | 403 | 403 | да (не себе: 400) | `test_access_matrix[PATCH …/role]`, `test_auth_bypass.py` §6 |
| `GET /api/v1/analytics/appointments/summary` | 401 | 403 | 403 | да | `test_access_matrix[GET …/appointments/summary]` |
| Остальные методы на этих адресах (`DELETE`, `PUT`, `GET /donations`…) | 405 | 405 | 405 | 405 | `test_other_http_methods_are_not_served` |

## Что матрица не покрывает

- **Заказы и пожертвования анонимны по замыслу**: у `shop_orders` и `donations` нет владельца, а операций чтения
  по номеру нет (`GET /orders/{id}` ждёт SCRUM-27), поэтому проверять IDOR пока не на чем. Когда эндпоинт появится,
  в матрицу добавляются строки «свой / чужой заказ» и тест «Б читает заказ А — 404». Заготовка:
  `test_order_tracking.py`, тест с `xfail(reason="SCRUM-27")`.
- **Сервис аналитики (порт 8000) не проверяет роли вообще**, поэтому в матрицу он не входит. Это замечание
  SEC-01 в `owasp-review.md`: после его исправления строки аналитики добавляются сюда.
- Операции записи к священнику (SCRUM-24/37) в `dev` отсутствуют: строки появятся вместе с кодом.

### Booking and tracking
Only parishioners list priests and request bookings. Both participants list their own appointments.
Priests manage their own slots and statuses. Parishioners see only free slots. Admin has no booking access.
The receipt UUID grants read access to order details. Only admins change order status.
