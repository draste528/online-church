"""Error answers for the OpenAPI schema (Swagger). 422 is added by FastAPI itself."""

DESCRIPTIONS = {
    400: "Запрос нельзя выполнить",
    401: "Нет входа: токен или cookie отсутствуют, недействительны или истекли; при входе — неверный email или пароль",
    403: "Недостаточно прав",
    404: "Не найдено",
    409: "Конфликт с текущим состоянием",
    423: "Аккаунт временно заблокирован, см. заголовок Retry-After",
    429: "Слишком много запросов, см. заголовок Retry-After",
    502: "ИИ-сервис ответил ошибкой",
    503: "База данных временно недоступна",
    504: "ИИ-сервис не ответил вовремя",
}


def errors(*codes: int) -> dict[int | str, dict]:
    return {code: {"description": DESCRIPTIONS[code]} for code in codes}
