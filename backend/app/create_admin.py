"""Create an administrator account. The API never creates admins: registration is always a parishioner.

    python -m backend.app.create_admin --email admin@example.com --username admin
    docker compose exec backend_api python -m backend.app.create_admin --email ... --username ...

The password is asked twice with getpass (never a command-line argument: it would stay in the shell history)
and must pass the same rules as at registration. Uses DATABASE_URL like the backend itself.
"""
import argparse
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .api.auth import RegisterIn
from .core.security import hash_password, utcnow
from .db import get_engine, init_db
from .models import User


def read_password() -> str:
    password = getpass.getpass("Пароль администратора: ")
    if getpass.getpass("Повторите пароль: ") != password:
        raise SystemExit("Пароли не совпадают.")
    return password


def create_admin(session: Session, email: str, username: str, password: str) -> User:
    """Validate like POST /register, then store the user with role admin. Raises ValueError with a message."""
    try:
        data = RegisterIn(email=email, username=username, password=password)
    except ValidationError as exc:
        raise ValueError("; ".join(err["msg"].removeprefix("Value error, ") for err in exc.errors())) from None
    taken = session.scalar(
        select(User.user_id).where(or_(User.email == data.email, func.lower(User.username) == data.username.lower()))
    )
    if taken:
        raise ValueError("Пользователь с таким email или именем уже существует.")
    user = User(
        email=data.email,
        username=data.username,
        password_hash=hash_password(data.password),
        role="admin",
        email_verified_at=utcnow(),  # whoever runs this on the server vouches for the address
        preferred_language=data.preferred_language,
    )
    session.add(user)
    session.commit()
    return user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create an administrator account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", required=True)
    args = parser.parse_args(argv)

    engine = get_engine()
    available, detail = init_db(engine, seed=False)
    if not available:
        print(f"База данных недоступна: {detail}", file=sys.stderr)
        return 1
    password = read_password()
    with Session(engine) as session:
        try:
            user = create_admin(session, args.email, args.username, password)
        except ValueError as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 1
        print(f"Администратор создан: user_id={user.user_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
