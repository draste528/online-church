# Матрица трассируемости требований

Матрица связывает пользовательские сценарии с задачами, реализацией и проверками. Здесь перечислены **действующие ссылки на исходники**; итоговые номера тест-кейсов необходимо поддерживать в команде.

| Требование / сценарий | Jira | Код | Проверка |
| --- | --- | --- | --- |
| Регистрация и вход | SCRUM-30, SCRUM-31 | [auth.py](../../backend/app/api/auth.py), [LoginPage](../../frontend/src/pages/LoginPage.tsx), [RegisterPage](../../frontend/src/pages/RegisterPage.tsx) | [test_auth.py](../../backend/tests/test_auth.py), [frontend auth tests](../../frontend/tests/auth.test.mjs) |
| Проверка ролей и доступа | SCRUM-32 | [security.py](../../backend/app/security.py) | [test_auth_bypass.py](../../backend/tests/test_auth_bypass.py) |
| Просмотр каталога | SCRUM-12 | [items.py](../../backend/app/api/items.py), [ShopPage](../../frontend/src/pages/ShopPage.tsx) | [test_shop.py](../../backend/tests/test_shop.py) |
| Оформление заказа | SCRUM-27 | [orders.py](../../backend/app/api/orders.py), [OrderTrackingPage](../../frontend/src/pages/OrderTrackingPage.tsx) | [test_order_tracking.py](../../backend/tests/test_order_tracking.py) |
| Пожертвования | SCRUM-13 | [donations.py](../../backend/app/api/donations.py), [DonatePage](../../frontend/src/pages/DonatePage.tsx) | [test_donations.py](../../backend/tests/test_donations.py) |
| ИИ-консультант | SCRUM-15 | [chat.py](../../backend/app/api/chat.py), [ChatPage](../../frontend/src/pages/ChatPage.tsx) | [test_chat_endpoint.py](../../backend/tests/test_chat_endpoint.py) |
| Метрики аудитории | SCRUM-33 | [analytics API](../../analytics/src/api/routes/registrations.py) | [test_registrations_summary.py](../../analytics/tests/test_registrations_summary.py) |
| Запись к священнику | SCRUM-24 | [appointment_analytics.py](../../backend/app/api/appointment_analytics.py) (только аналитическая часть) | [test_appointment_analytics.py](../../backend/tests/test_appointment_analytics.py); полноту API записи требуется проверить |

Важное замечание: номер Jira в строке — связь с планом, **не доказательство завершённости каждой части реализации**. Для новых сценариев добавляйте acceptance-тест и обновляйте строку в том же PR.
