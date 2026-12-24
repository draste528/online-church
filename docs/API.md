# API «Онлайн-Церковь»

Формат обмена — JSON (`Content-Type: application/json`). Базовый адрес backend: `http://localhost:8080`, аналитики: `http://localhost:8000`. Авторизованные запросы содержат заголовок `Authorization: Bearer <JWT>`.

Единый формат ошибки:

```json
{ "detail": "Описание ошибки" }
```

Коды: `200 OK`, `201 Created`, `400/422` — ошибка валидации, `401` — нет токена или токен недействителен, `403` — нет прав, `404` — не найдено, `409` — уже существует, `423` — аккаунт временно заблокирован после неудачных входов, `429` — слишком много запросов (заголовок `Retry-After`), `503` — недоступна база данных.

Ошибка валидации `422` содержит список полей (значения, которые прислал клиент, в ответ не возвращаются):

```json
{ "detail": [ { "loc": ["body", "card_number"], "msg": "Номер карты: 16 цифр в четыре группы по четыре (пробелы и дефисы допустимы).", "type": "value_error" } ] }
```

Каждый ответ backend и analytics содержит заголовок `X-Request-ID` (8 символов): тот же идентификатор стоит в строках лога этого запроса.

## Система
| Метод | Путь | Описание |
|---|---|---|
| GET | `/health` | `{"status": "ok", "service": "online-church-backend"}` |

## Авторизация
Вход выдаёт два токена:
- **access-токен** — JWT в теле ответа, живёт `expires_in` секунд (`ACCESS_TOKEN_MINUTES`, по умолчанию 15 минут). Клиент держит его в памяти (не в `localStorage`) и шлёт в каждом защищённом запросе: `Authorization: Bearer <access_token>`. В Swagger (`/docs`) — кнопка **Authorize**, в поле вставить сам токен без слова `Bearer`.
- **refresh-токен** — случайная строка (не JWT) только в cookie `refresh_token`: `HttpOnly; SameSite=Strict; Path=/api/v1/auth`, плюс `Secure` при `COOKIE_SECURE=true` (по умолчанию `false` в разработке, `true` при `ENVIRONMENT=production`). Живёт `REFRESH_TOKEN_DAYS` (7 дней). В теле ответа не возвращается; JavaScript его не видит, браузер сам отправляет его на `/api/v1/auth/*`. В БД хранится только SHA-256 от токена.

**Claims access-токена**: `sub` (user_id), `role`, `iat`, `exp`, `jti`, `iss = "online-church"`, `aud = "online-church-web"`. Подпись — `JWT_ALGORITHM` (`HS256`, допустимы `HS384`/`HS512`) с секретом `JWT_SECRET` (не короче 32 символов; при `ENVIRONMENT=production` без него сервис не стартует). Токен с `alg: none`, чужой подписью или другим алгоритмом, просроченный, с другим `iss`/`aud` или без обязательных claims — `401`. `role` в токене — подсказка для клиента: сервер на каждом запросе читает роль и признак удаления из БД, поэтому смена роли или удаление действуют сразу.

**Ротация refresh-токена**: каждый `/refresh` отзывает присланный токен и выдаёт новый (новая cookie) в той же «семье» (`family_id` — одна семья на один вход). Если приходит уже отозванный токен, считается, что его украли: отзывается вся семья, ответ `401`, и этот вход заканчивается на всех устройствах. Другие входы пользователя (другие семьи) не затрагиваются.

**Защита от перебора**:
- **блокировка аккаунта**: после `LOGIN_MAX_ATTEMPTS` (5) неверных паролей подряд аккаунт блокируется на `LOGIN_LOCK_MINUTES` (15 мин): `423` «Слишком много попыток, попробуйте через N мин.» с заголовком `Retry-After` (секунды), даже для верного пароля. Ответ `423` приходит уже на пятую неудачу. Успешный вход сбрасывает счётчик. Неверный текущий пароль в `/change-password` считается так же.
- **лимит по IP**: все `/api/v1/auth/*` вместе — не больше `AUTH_RATE_LIMIT_PER_MINUTE` (20) запросов в минуту с одного IP, сверх — `429` с `Retry-After`. Заказы, пожертвования и сообщения ИИ-консультанту — каждый не больше `WRITE_RATE_LIMIT_PER_MINUTE` (30) в минуту с одного IP. Счётчик в памяти процесса (несколько экземпляров backend считают отдельно, TODO: Redis).

**Роли**: `parishioner` (все зарегистрированные), `priest`, `admin`. Через API администратор не создаётся никогда, только командой на сервере (пароль спрашивается дважды, правила те же, что при регистрации):
```bash
python -m backend.app.create_admin --email admin@example.com --username admin
docker compose exec backend_api python -m backend.app.create_admin --email admin@example.com --username admin
```

Запросы к `/auth/*` из браузера делаются с `credentials: 'include'`. Поэтому CORS работает с `Access-Control-Allow-Credentials: true` и списком конкретных адресов (`CORS_ORIGINS`, по умолчанию `http://localhost:3000`); `*` backend не принимает и не стартует.

| Метод и путь | Доступ | Успех | Ошибки |
|---|---|---|---|
| POST `/auth/register` | гость | `201` профиль | `409` занято, `422` поля, `429` |
| POST `/auth/verify-email` | гость | `204` | `400` ссылка недействительна, `429` |
| POST `/auth/resend-verification` | access | `204` | `401`, `429` |
| POST `/auth/login` | гость | `200` токен + cookie | `401` неверно, `423` блокировка, `422`, `429` |
| POST `/auth/refresh` | cookie | `200` токен + новая cookie | `401` (cookie удаляется), `429` |
| POST `/auth/logout` | cookie | `204` | `429` |
| GET `/auth/me` | access | `200` профиль | `401`, `429` |
| PATCH `/auth/me` | access | `200` профиль | `401`, `422`, `429` |
| POST `/auth/change-password` | access | `204` | `401`, `422`, `423`, `429` |

### POST `/api/v1/auth/register` (Гость)
```json
// Request: обязательны username, email, password, остальное необязательно
{
  "username": "olga", "email": "olga@example.com", "password": "Str0ngPass1",
  "first_name": "Ольга", "last_name": "Иванова",
  "analytics_consent": true, "birth_year": 1990, "city": "Минск",
  "acquisition_source": "parish", "preferred_language": "ru",
  "utm_source": "vk", "utm_medium": "social", "utm_campaign": "easter",
  "referrer_domain": "https://www.example.com/news?id=1", "device_type": "mobile"
}
// Response 201 — тот же профиль, что /auth/me (user_id, username, email, role и поля профиля)
{
  "user_id": "3f2b...", "username": "olga", "email": "olga@example.com",
  "first_name": "Ольга", "last_name": "Иванова", "role": "parishioner", "email_verified": false,
  "analytics_consent": true, "birth_year": 1990, "city": "Минск", "preferred_language": "ru"
}
```
- Роль всегда `parishioner`. Поле, которого нет в списке выше (`role`, `is_deleted`, ...), — `422` «Это поле нельзя передавать.» с `loc` этого поля (защита от mass assignment).
- `username`: 3–30 символов, латинские буквы, цифры, `_`, `.`, `-`. Email приводится к нижнему регистру; email и `username` уникальны без учёта регистра (в БД — уникальный индекс на `lower(username)`). Занято — `409` «Пользователь с таким email или именем уже существует.» (не уточняется, что именно).
- **Пароль**: от `PASSWORD_MIN_LENGTH` (10) до 128 символов, есть буква и цифра, не совпадает с email или `username` и не входит в список частых паролей (`backend/app/data/common_passwords.txt`), всё без учёта регистра. Иначе `422` с `loc: ["body", "password"]`. Хранится только хеш Argon2id (`$argon2id$...`); старые bcrypt-хеши (до BE-006) принимаются и при входе заменяются на Argon2id.
- Поля профиля: `birth_year` — от 1900 до «текущий год − 14»; `city` — до 80 символов; `acquisition_source` — `friends | search | social | parish | other`; `preferred_language` — `ru | en | be`, по умолчанию `ru`; `utm_source`, `utm_medium`, `utm_campaign` — до 100 символов; `device_type` — `mobile | tablet | desktop`. Неверное значение — `422` с `loc` этого поля. Пустая строка сохраняется как `null`.
- `birth_year` и `city` сохраняются только при `analytics_consent: true`, иначе записывается `null` (в БД — ограничение `ck_users_demographics_consent`).
- `referrer_domain` сервер обрезает до домена: без схемы, порта, пути и параметров, в нижнем регистре (`https://WWW.Example.com/a?b` → `www.example.com`); не похожее на домен значение сохраняется как `null`.
- UTM-метки, `referrer_domain`, `device_type` и `acquisition_source` нужны только аналитике и в профиле не возвращаются.

### POST `/api/v1/auth/verify-email` (Гость)
```json
{ "token": "<токен из письма>" }
```
После регистрации на почту уходит ссылка `FRONTEND_URL/verify-email#<токен>`, действует 24 часа. Страница берёт токен из адреса после `#` и отправляет сюда. Ответ `204`, повторное открытие ссылки тоже `204`. Поддельный или просроченный токен — `400`. До подтверждения (`email_verified: false` в профиле) работает всё, кроме записи к священнику.

### POST `/api/v1/auth/resend-verification` (любая роль)
Отправляет письмо ещё раз, не чаще раза в минуту (`429` с `Retry-After`). Ответ `204`; если email уже подтверждён, письмо не отправляется.

### POST `/api/v1/auth/login`
```json
// Request
{ "email": "olga@example.com", "password": "Str0ngPass1" }
// Response 200 (+ Set-Cookie: refresh_token=...; HttpOnly; SameSite=Strict; Path=/api/v1/auth; Max-Age=604800)
{ "access_token": "<JWT>", "token_type": "bearer", "expires_in": 900, "role": "parishioner" }
```
- Неверный email или пароль, удалённый пользователь — `401` «Неверный email или пароль.» Для несуществующего email сервер всё равно проверяет пароль по фиктивному хешу, чтобы время ответа не выдавало, зарегистрирован ли email.
- Блокировка после неудач подряд — `423` (см. выше). Успешный вход сбрасывает счётчик и записывает `last_login_at` и `last_seen`.

### POST `/api/v1/auth/refresh` (по cookie)
Тело не нужно. По cookie `refresh_token` возвращает новый access-токен в том же формате, что `/login`, и новую cookie (ротация). Нет cookie, она неизвестна, отозвана, истекла или пользователь удалён — `401` «Сессия истекла. Войдите снова.», cookie удаляется. Повторное использование отозванного токена отзывает все токены этого входа (см. «Ротация»). Так фронтенд восстанавливает вход после F5 и продлевает истёкший access-токен; параллельные запросы `/refresh` из одной вкладки нужно объединять в один (иначе второй запрос придёт со старой cookie и будет принят за кражу).

### POST `/api/v1/auth/logout` (по cookie)
Отзывает refresh-токен из cookie и удаляет cookie (`Max-Age=0`). Ответ `204` без тела, в том числе если cookie не было. Access-токен не нужен. Другие входы пользователя (другие браузеры) не затрагиваются.

### GET `/api/v1/auth/me` (любая роль)
```json
{
  "user_id": "3f2b...", "username": "olga", "email": "olga@example.com",
  "first_name": "Ольга", "last_name": "Иванова", "role": "parishioner", "email_verified": false,
  "analytics_consent": true, "birth_year": 1990, "city": "Минск", "preferred_language": "ru"
}
```
Без токена или с плохим токеном — `401` с заголовком `WWW-Authenticate: Bearer`. `password_hash`, `failed_login_attempts`, `locked_until` и поля для аналитики не возвращаются ни одним эндпоинтом.

### PATCH `/api/v1/auth/me` (любая роль)
```json
{ "first_name": "Ольга", "last_name": "Петрова", "analytics_consent": true, "city": "Гродно", "birth_year": 1985, "preferred_language": "en" }
```
Меняются только `first_name`, `last_name`, `city`, `birth_year`, `preferred_language`, `analytics_consent`; поля, которых нет в запросе, не меняются, остальные (`role`, `email`, `username`, ...) игнорируются. Если согласие отозвано (`analytics_consent: false`) или его нет, `birth_year` и `city` обнуляются. Ответ — профиль, как в `GET /me`.

### POST `/api/v1/auth/change-password` (любая роль)
```json
{ "current_password": "Str0ngPass1", "new_password": "N3wPassword!" }
```
Ответ `204`. Неверный текущий пароль — `422` с `loc: ["body", "current_password"]` (считается как неудачный вход, на пятой подряд — `423`); новый пароль не по правилам регистрации — `422` с `loc: ["body", "new_password"]`. После смены все refresh-токены пользователя отзываются (все устройства выйдут при следующем `/refresh`), текущий браузер получает новую cookie. Уже выданные access-токены действуют до своего срока (до `ACCESS_TOKEN_MINUTES`).

### PATCH `/api/v1/users/{user_id}/role` (admin)
```json
{ "role": "priest" }
```
Роли: `parishioner`, `priest`, `admin`. Ответ — профиль пользователя, как в `/auth/me`. Свою роль изменить нельзя (`400`), неизвестный пользователь — `404`.

## Церковная лавка (экран «Лавка»)
Каталог и заказы хранятся в БД (таблицы `items`, `shop_orders`, `shop_order_lines`, история статусов — `shop_order_events`). Пустой каталог при старте backend заполняется демо-товарами (`SEED_ON_STARTUP=false` отключает). Если БД недоступна, эндпоинты отвечают `503`.

### GET `/api/v1/items`
Все параметры необязательные: `category`, `is_available`, `q` (поиск без учёта регистра по названию и описанию, в том числе по кириллице), `min_price`, `max_price`, `sort` (`default`, `price_asc`, `price_desc`, `title`).
Категории: `candle`, `icon`, `prosphora`, `incense`, `cross`, `literature`.
```json
// GET /api/v1/items?category=candle&is_available=true&sort=price_asc
[
  { "item_id": "7c1b8a52-0c3e-4a6e-9a47-3d4a1f9c2b10", "title": "Свеча восковая церковная", "description": "Натуральный воск, для домашней молитвы.",
    "category": "candle", "price": 1.5, "stock_quantity": 200, "image_url": null, "is_available": true }
]
```
### GET `/api/v1/search`
Расширенный поиск по каталогу: в названии или описании должно встретиться каждое слово из `q` (обязателен, 1–100 символов, без учёта регистра).
Необязательные: `category`, `min_price`, `max_price`, `date_from`, `date_to` (день добавления, UTC), `in_stock`, `sort` (`relevance`, `price_asc`, `price_desc`, `title`, `newest`), `page` (с 1), `size` (1–50, по умолчанию 12).
```json
// GET /api/v1/search?q=свеча&category=candle&sort=price_asc&page=1&size=12
{ "total": 1, "page": 1, "size": 12,
  "items": [ { "item_id": "...", "title": "Свеча", "snippet": "...", "category": "candle", "price": 2.5, "is_available": true, "created_at": "2026-12-18T09:00:00Z" } ] }
```
`422` — пустой запрос, дата «с» позже «по» или минимальная цена больше максимальной.

### GET `/api/v1/items/categories`
Категории, в которых есть товары, со счётчиком: `[{ "category": "candle", "count": 3 }]`.
### GET `/api/v1/items/{item_id}`
Один товар (`item_id` — UUID); `404`, если товара нет, `422`, если идентификатор не UUID.
### POST `/api/v1/orders`
Оформление корзины. Проверка остатков, сохранение заказа и списание остатков выполняются в одной транзакции; повторяющиеся строки суммируются; когда остаток доходит до нуля, товар становится недоступным (`is_available = false`).
```json
// Request: 1..50 строк, quantity 1..99, customer_name необязательно (до 80 символов)
{ "lines": [ { "item_id": "7c1b8a52-0c3e-4a6e-9a47-3d4a1f9c2b10", "quantity": 2 } ], "customer_name": "Ольга" }
// Response 201
{ "order_id": "5e0f...", "status": "accepted", "total": 3.0,
  "lines": [ { "item_id": "7c1b...", "title": "Свеча восковая церковная", "quantity": 2, "unit_price": 1.5, "line_total": 3.0 } ] }
```
Ответы: `404` — товара нет, `409` — товар недоступен или не хватает остатка (заказ не сохраняется и остатки не меняются), `422` — неверный запрос.
Вместе с заказом записывается первое событие истории — `accepted`.
Гость может оформить заказ без токена (`user_id = NULL`); если передан `Authorization: Bearer`, заказ связывается с пользователем (`shop_orders.user_id`). Переданный, но недействительный или истёкший токен — `401` (клиент обновляет токен и повторяет запрос).

### Статусы заказа
| код | смысл |
|---|---|
| `accepted` | Принят |
| `assembling` | Собирается |
| `ready` | Готов к выдаче |
| `completed` | Получен |
| `cancelled` | Отменён |

Разрешённые переходы: `accepted → assembling → ready → completed`; `cancelled` — только из `accepted` или `assembling`. `completed` и `cancelled` — финальные статусы. Любой другой переход — `409`.

### GET `/api/v1/orders/{order_id}`
Заказ со строками и историей статусов (от старых событий к новым). Время — ISO-8601 в UTC.
```json
{ "order_id": "5e0f...", "status": "assembling", "created_at": "2026-11-20T10:00:00Z", "total": 12.5,
  "lines": [ { "item_id": "7c1b...", "title": "Свеча восковая церковная", "quantity": 2, "unit_price": 3.0, "line_total": 6.0 } ],
  "history": [ { "status": "accepted", "at": "2026-11-20T10:00:00Z", "note": null },
               { "status": "assembling", "at": "2026-11-20T10:15:00Z", "note": "собираем" } ] }
```
Ответы: `404` — заказа нет, `422` — идентификатор не UUID.

### PATCH `/api/v1/orders/{order_id}/status`
Смена статуса — только `admin` и `priest` (`Authorization: Bearer`): без токена `401`, другая роль `403`.
```json
// Request: note необязательно, до 200 символов
{ "status": "ready", "note": "можно забирать" }
```
Ответ `200` — заказ в том же формате, что у GET. При переходе в `cancelled` товары возвращаются на склад (`stock_quantity` увеличивается, `is_available = true`) в той же транзакции.
Ответы: `404` — заказа нет, `409` — запрещённый переход (статус и история не меняются), `422` — неизвестный статус или слишком длинный `note`.

### Запросы администратора (проектируются)
`POST /api/v1/items`, `PUT /api/v1/items/{item_id}` и `DELETE /api/v1/items/{item_id}` (admin) пока не реализованы.

## Записки (экран «Требы»)
### POST `/api/v1/treby` (Прихожанин)
Типы: `health`, `repose`, `sorokoust`, `moleben`, `blessing`. От 1 до 15 имён.
```json
// Request
{ "treba_type": "health", "commemoration_names": ["Алексий", "Ольга", "болящ. Сергий"], "donation_amount": 200.0 }
// Response 201
{ "status": "success", "order_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "message": "Записка принята к поминовению на Литургии", "minecraft_blocks_awarded": 200 }
```
### GET `/api/v1/treby/my`
Список записок пользователя: `[{ "order_id": "...", "treba_type": "health", "commemoration_names": [...], "status": "submitted", "created_at": "..." }]`

### PATCH `/api/v1/treby/{order_id}` (priest)
```json
{ "status": "completed" }
```
Статусы: `submitted`, `accepted`, `completed`, `cancelled`.

## Пожертвования
> **Оплата демонстрационная.** Деньги не списываются: если формат данных карты верен, платёж считается успешным. Номер карты и CVC не сохраняются и не пишутся в лог, в ответе возвращаются только последние 4 цифры.

### POST `/api/v1/donations`
Фонды: `general`, `temple_restoration`, `choir`, `charity`, `minecraft_church`. Валюта всегда `USD` (доллары США).

| Поле | Правило |
|---|---|
| `amount` | число больше 0, не больше 5 000, не более двух знаков после запятой (форма на сайте принимает от 1 до 5 000) |
| `target_fund` | один из фондов выше |
| `card_number` | 4 группы по 4 цифры; пробелы и дефисы допустимы |
| `card_expiry` | `ММ/ГГ`, не в прошлом (карта действует до конца указанного месяца) |
| `card_cvc` | ровно 3 цифры |

```json
// Request
{ "amount": 25.0, "target_fund": "minecraft_church", "card_number": "4111 1111 1111 1111", "card_expiry": "12/30", "card_cvc": "123" }
// Response 201
{ "donation_id": "9b7e...", "payment_status": "completed", "amount": 25.0, "currency": "USD",
  "target_fund": "minecraft_church", "transaction_reference": "DON-20261015-4C343934121D",
  "card_last4": "1111", "minecraft_blocks_awarded": 25, "created_at": "2026-10-15T19:31:28Z", "demo": true }
```
`minecraft_blocks_awarded` равен целой части суммы для фонда `minecraft_church` (1 доллар = 1 блок) и `0` для остальных фондов. Ответ `422` — неверные поля, `503` — база данных недоступна. Запись создаётся в таблице `donations` со статусом `completed`. Как и заказ, пожертвование может сделать гость; с `Authorization: Bearer` записывается `user_id`, недействительный токен — `401`.

## Запись к священнику
Схемы запросов и ответов — в [api/openapi.yaml](../api/openapi.yaml) (генерируется из FastAPI, сверяйте с `/openapi.json`).
Все операции требуют `Authorization: Bearer`: без токена `401`, не та роль `403`. Время в ответах — UTC, в запросах — ISO-8601 с обязательным смещением; «день» — сутки по Москве (UTC+03:00). Слот длится 30 минут.

| Операция | parishioner | priest | admin |
|---|---|---|---|
| `GET /api/v1/priests` | да | 403 | 403 |
| `GET /api/v1/appointments/slots` | свободные | свои — все, чужие — свободные | 403 |
| `POST /api/v1/appointments/slots` | 403 | да | 403 |
| `DELETE /api/v1/appointments/slots/{slot_id}` | 403 | только свой (чужой — 404) | 403 |
| `POST /api/v1/appointments` | да, если email подтверждён | 403 | 403 |
| `GET /api/v1/appointments` | только свои | только назначенные ему | 403 |
| `PATCH /api/v1/appointments/{appointment_id}` | 403 | только назначенные ему (чужая — 404) | 403 |

Конфликты отвечают `409` с кодом: `{ "detail": { "code": "SLOT_TAKEN", "message": "Это время уже занято." } }`.

| Код | Когда |
|---|---|
| `SLOT_ALREADY_EXISTS` | священник уже открыл слот на это время |
| `SLOT_NOT_CLOSABLE` | на слот есть неотклонённая запись |
| `SLOT_TAKEN` | слот уже занят другой записью |
| `IDEMPOTENCY_KEY_REUSED` | тот же `Idempotency-Key` пришёл с другим телом запроса |
| `INVALID_TRANSITION` | недопустимая смена статуса |

Запись с неподтверждённым email — `403` с `detail.code = "EMAIL_NOT_VERIFIED"`.

### GET `/api/v1/priests`
`[{ "user_id": "...", "first_name": "Иоанн", "last_name": "Петров" }]`
### GET `/api/v1/appointments/slots?priest_id=...&date=2026-12-21`
`[{ "slot_id": "...", "scheduled_at": "2026-12-21T07:00:00Z", "is_free": true }]`

Свободный слот — без записи или с отклонённой записью. Всем, кроме самого священника, отдаются только свободные слоты в будущем.
### POST `/api/v1/appointments/slots` (priest)
```json
{ "scheduled_at": "2026-12-21T10:00:00+03:00" }
```
Ответ `201` — слот, как в GET. `422` — время в прошлом, дальше 60 дней, не кратно 30 минутам или без смещения.
### DELETE `/api/v1/appointments/slots/{slot_id}` (priest)
Ответ `204`.
### POST `/api/v1/appointments` (parishioner)
Заголовок `Idempotency-Key: <UUID>` обязателен. Типы: `confession`, `pastoral_talk`, `baptism_counseling`. `notes` необязательно, до 1000 символов.
```json
// Request
{ "priest_id": "...", "scheduled_at": "2026-12-21T10:00:00+03:00", "appointment_type": "pastoral_talk", "notes": "Беседа о посте" }
// Response 201
{ "appointment_id": "...", "status": "requested" }
```
Повтор с тем же ключом и телом возвращает первый результат и не создаёт вторую запись, поэтому после сбоя сети или `503` запрос повторяют с прежним ключом. `404` — нет такого слота или священника, `422` — время уже прошло или неверные поля.
### GET `/api/v1/appointments?limit=20&offset=0`
От новых к старым; `limit` 1–100.
```json
{ "items": [ { "appointment_id": "...", "scheduled_at": "2026-12-21T07:00:00Z", "created_at": "2026-12-18T09:00:00Z",
               "appointment_type": "pastoral_talk", "status": "requested", "notes": null,
               "priest": { "user_id": "...", "first_name": "Иоанн", "last_name": "Петров" },
               "parishioner": { "user_id": "...", "first_name": "Ольга", "last_name": "Иванова" } } ],
  "total": 1, "limit": 20, "offset": 0 }
```
### PATCH `/api/v1/appointments/{appointment_id}` (priest)
```json
{ "status": "approved" }
```
`requested → approved | rejected` — до начала встречи; `approved → completed` — через 30 минут после начала. `rejected` и `completed` — финальные, отклонение освобождает слот. Ответ `200` — запись, как в списке.

Каждое создание и смена статуса в той же транзакции пишут событие для недельного отчёта ([appointment-analytics.md](appointment-analytics.md)). Существующей базе нужны миграции `analytics/sql/06_appointment_metrics.sql` и `analytics/sql/08_appointment_slots.sql`, без них запись отвечает `503`.

## ИИ-консультант
### POST `/api/v1/chats/messages` (реализовано)
```json
// Request: content 1..2000 символов, history — до 20 предыдущих реплик (модели уходят последние 10)
{ "content": "Как правильно готовиться к исповеди?", "history": [ { "role": "user", "content": "Мир вам" }, { "role": "assistant", "content": "…" } ] }
// Response 200
{ "reply": "…текст ответа…", "disclaimer": "Разговор с ИИ-консультантом не заменяет таинство исповеди и личную беседу со священником.", "mode": "ai" }
```
`mode` — `ai` (ответ модели) или `demo` (ключ выбранного провайдера не задан). Ошибки сервиса ИИ приходят как `502`/`504` с понятным текстом в поле `detail` (всегда с кодом HTTP).

Провайдер выбирает переменная `CHAT_PROVIDER`: `openrouter` (по умолчанию, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_MAX_TOKENS`, `OPENROUTER_REASONING`) или `hive` (`HIVE_API_KEY`, `HIVE_MODEL`, `HIVE_BASE_URL`, `HIVE_TIMEOUT_SECONDS`, `HIVE_MAX_TOKENS`, `HIVE_REASONING_EFFORT`, `HIVE_TEMPERATURE`). В `OPENROUTER_MODEL` и `HIVE_MODEL` можно перечислить несколько моделей через запятую: при перегрузке или лимите запросов используется следующая. Формат ответа и тексты ошибок у обоих провайдеров одинаковые. Проверка связи с The Hive: `HIVE_API_KEY=... python -m backend.app.check_hive --chat "Как молиться?"`.

### POST `/api/v1/chats/ai/messages` (проект для авторизованных пользователей)
```json
// Request
{ "chat_id": null, "text_content": "Как правильно готовиться к исповеди?" }
// Response 200
{ "chat_id": "...", "reply": "…текст ответа…",
  "disclaimer": "Разговор с ИИ не заменяет таинство исповеди." }
```

## Общий чат прихода: WebSocket `/ws/group`
Только для вошедших пользователей, сообщения получают те, кто сейчас онлайн; история не хранится. В Swagger WebSocket не показывается.

1. Клиент подключается и в течение 10 секунд первым сообщением шлёт access-токен: `{ "type": "auth", "token": "<JWT>" }`. В адресе токен не передаётся, чтобы не попасть в логи.
2. Сервер рассылает число подключений: `{ "type": "presence", "online": 3 }`. Первое такое сообщение означает, что вход принят.
3. Отправка: `{ "type": "message", "text": "Мир вам" }`, от 1 до 2000 символов, не больше 30 сообщений в минуту.
4. Всем приходит `{ "type": "message", "id": "...", "author": "olga", "text": "Мир вам", "at": "2026-12-18T09:00:00+00:00" }`. Автора (`username`) ставит сервер.
5. Ошибка не разрывает соединение: `{ "type": "error", "text": "..." }`.

Коды закрытия: `4401` — токен не принят или пользователь удалён (обновить токен и подключиться снова), `1008` — чужой `Origin`, `1013` — уже 100 подключений.

## Аналитика записи к священнику (основной API, порт 8080)

### GET `/api/v1/analytics/appointments/summary`

Требует Bearer JWT и действующую роль `admin`. Параметров запроса нет. Ответ содержит до восьми полных недель по Москве в порядке возрастания. Неделя доступна с 01:00 следующего понедельника при готовой витрине. Если любой ненулевой счётчик меньше пяти, все четыре счётчика недели возвращаются как `null` с `suppressed: true`.

```json
{
  "timezone": "Europe/Moscow",
  "minimum_group": 5,
  "weeks": [
    {
      "week_start": "2026-11-16",
      "requested": 12,
      "approved": 8,
      "rejected": 0,
      "completed": 5,
      "suppressed": false
    }
  ]
}
```

`401` — требуется действующая авторизация. `403` — требуется роль администратора. `422` — переданы параметры. `503` — сбор ещё выключен, просрочен срез или витрина недоступна. После активации без полных готовых недель `weeks` пуст. Словарь метрик, транзакционный контракт и запуск описаны в [appointment-analytics.md](appointment-analytics.md).

## Аналитика (порт 8000)
Отчёты доступны только роли `admin`: нужен заголовок `Authorization: Bearer <access-токен>` от `POST /api/v1/auth/login` основного API (у сервисов общий `JWT_SECRET`). Ответы: `401` — нет токена или он недействителен, `403` — другая роль, `503` — не задан `JWT_SECRET`. Роль берётся из токена, поэтому снятие роли действует после его истечения (`ACCESS_TOKEN_MINUTES`).

| Метод | Путь | Доступ | Описание |
|---|---|---|---|
| GET | `/api/v1/analytics/summary?target_date=2026-09-20` | admin | сборы по фондам за день (витрина `mart_daily_finances`) |
| GET | `/api/v1/analytics/funds-distribution` | admin | распределение сборов по фондам |
| GET | `/api/v1/analytics/donations/summary` | все | статистика пожертвований (см. ниже) |
| GET | `/api/v1/analytics/orders/summary?days=14&top=5` | admin | статистика заказов лавки (см. ниже) |
| GET | `/api/v1/analytics/registrations/summary?days=30&min_group=5` | admin | кто регистрируется: динамика, каналы, устройства, возраст и город (с согласием), активация — см. [registration-analytics.md](registration-analytics.md) |
| GET | `/api/v1/analytics/sessions/summary` | admin | сводка по сессиям посетителей |
| POST | `/api/v1/analytics/sessions` | все | запись сессии из браузера (JSON, в том числе `text/plain` от `navigator.sendBeacon`); существующей базе нужна миграция `analytics/sql/04_user_sessions_schema.sql`; `422` — значения вне допустимых границ, `429` + `Retry-After` — больше `SESSIONS_RATE_LIMIT_PER_MINUTE` (30) запросов в минуту с одного IP |
| GET | `/health` | все | проверка работоспособности |

### GET `/api/v1/analytics/donations/summary`
Считается по таблице `donations` (только `payment_status = 'completed'` и `currency = 'USD'`). Часы суток даны во временной зоне `ANALYTICS_TIMEZONE` (по умолчанию `Europe/Moscow`).
```json
{ "currency": "USD", "total_amount": 899.25, "donations_count": 24, "average_amount": 37.47,
  "by_fund": [ { "fund": "temple_restoration", "total": 400.0, "count": 4, "share_percent": 44.5 } ],
  "by_hour": [ { "hour": 0, "count": 0, "total": 0.0 }, "... всего 24 элемента (0–23) ..." ],
  "peak_hour": 10, "timezone": "Europe/Moscow" }
```
Строки с другой валютой (например, старые `RUB`) в статистику не попадают. Если пожертвований нет: нули, `by_fund: []`, `peak_hour: null`. `503` — нет связи с базой данных.

### GET `/api/v1/analytics/orders/summary`
Считается по таблицам `shop_orders` и `shop_order_lines`; история статусов `shop_order_events` (SCRUM-27) подключается автоматически, когда таблица появится. Параметры: `days` — длина ряда `by_day` (1–90, по умолчанию 14), `top` — сколько самых продаваемых товаров вернуть (1–20, по умолчанию 5). Дни считаются во временной зоне `ANALYTICS_TIMEZONE`.
```json
{ "currency": "USD", "orders_count": 4, "active_orders": 2, "completed_orders": 1, "cancelled_orders": 1,
  "cancellation_rate_percent": 25.0, "revenue": 31.0, "average_order_value": 10.33, "items_sold": 8,
  "by_status": [ { "status": "accepted", "count": 1, "share_percent": 25.0 }, "... все 5 статусов ..." ],
  "funnel": [ { "status": "accepted", "reached": 4, "reached_percent": 100.0 }, "... assembling, ready, completed ..." ],
  "top_items": [ { "title": "Свеча", "quantity": 6, "revenue": 18.0 } ],
  "by_day": [ { "date": "2026-11-06", "orders": 1, "revenue": 18.5 } ],
  "fulfilment": { "tracking_available": true, "avg_hours_to_ready": 3.0, "avg_hours_to_completed": 6.0 },
  "timezone": "Europe/Moscow", "days": 14 }
```
Отменённые заказы входят в счётчики и `cancellation_rate_percent`, но не в выручку, `top_items` и `by_day.revenue`. `funnel` — сколько заказов дошло до шага (дошедший до `ready` учитывается и в `assembling`): с историей статусов — по событиям, без неё — по текущему статусу. Пока таблицы истории нет: `fulfilment.tracking_available = false`, времена `null`. `422` — `days`/`top` вне диапазона, `503` — нет связи с базой данных или таблиц лавки.

> Статус реализации: `/health`, лавка и заказы, пожертвования, чат и аналитика реализованы; остальные эндпоинты проектируются и реализуются по задачам Sprint 2–3.
