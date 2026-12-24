"""Group chat: who gets in, who a message is from, and what is refused."""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from backend.app.api import group_chat
from backend.app.core.security import create_access_token
from backend.app.db import init_db, make_engine
from backend.app.main import app
from backend.app.models import User

client = TestClient(app)


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)
    monkeypatch.setattr(group_chat, "get_engine", lambda: engine)
    group_chat.message_rate_limiter.clear()
    yield engine
    engine.dispose()


def person(engine, name: str) -> tuple[uuid.UUID, str]:
    with Session(engine) as session:
        user = User(username=name, email=f"{name}@example.com", password_hash="-", role="parishioner")
        session.add(user)
        session.commit()
        return user.user_id, create_access_token(user)[0]


def sign_in(socket, token: str) -> dict:
    socket.send_json({"type": "auth", "token": token})
    return socket.receive_json()


def close_code(socket) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        socket.receive_json()
    return closed.value.code


def test_message_reaches_everybody_under_the_real_username(engine):
    with client.websocket_connect("/ws/group?name=priest") as olga, client.websocket_connect("/ws/group") as anna:
        assert sign_in(olga, person(engine, "olga")[1]) == {"type": "presence", "online": 1}
        assert sign_in(anna, person(engine, "anna")[1]) == {"type": "presence", "online": 2}
        assert olga.receive_json()["online"] == 2
        olga.send_json({"type": "message", "text": "  Мир вам  ", "author": "priest"})
        for socket in (olga, anna):
            message = socket.receive_json()
            assert (message["author"], message["text"]) == ("olga", "Мир вам")
    assert not group_chat.clients


@pytest.mark.parametrize("first", [
    {"type": "auth", "token": "forged"}, {"type": "auth"}, {"type": "message", "text": "hi"}, [], "x" * 9000,
])
def test_nobody_gets_in_without_a_valid_token(first):
    with client.websocket_connect("/ws/group") as socket:
        socket.send_json(first)
        assert close_code(socket) == group_chat.CLOSE_UNAUTHORIZED


def test_silent_connection_is_closed(monkeypatch):
    monkeypatch.setattr(group_chat, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect("/ws/group") as socket:
        assert close_code(socket) == group_chat.CLOSE_UNAUTHORIZED


def test_foreign_origin_is_refused():
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect("/ws/group", headers={"Origin": "https://evil.example"}):
            pass
    assert refused.value.code == 1008


def test_bad_messages_and_flood_are_answered_with_an_error(engine, monkeypatch):
    monkeypatch.setattr(group_chat, "MESSAGES_PER_MINUTE", 1)
    with client.websocket_connect("/ws/group") as socket:
        sign_in(socket, person(engine, "olga")[1])
        for bad in ("not json", "[]", '{"type": "message"}', '{"type": "message", "text": " "}',
                    '{"type": "message", "text": "' + "x" * 2001 + '"}'):
            socket.send_text(bad)
            assert socket.receive_json()["type"] == "error"
        expected = ("message", "error")
        for kind in expected:
            socket.send_json({"type": "message", "text": "Мир вам"})
            assert socket.receive_json()["type"] == kind


def test_deleted_user_is_disconnected_at_the_next_message(engine):
    user_id, token = person(engine, "olga")
    with client.websocket_connect("/ws/group") as socket:
        sign_in(socket, token)
        with Session(engine) as session:
            session.get(User, user_id).is_deleted = True
            session.commit()
        socket.send_json({"type": "message", "text": "Мир вам"})
        assert close_code(socket) == group_chat.CLOSE_UNAUTHORIZED
