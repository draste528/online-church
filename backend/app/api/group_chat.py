"""Parish group chat over WebSocket `/ws/group`: signed-in users, messages reach those online now (no history).

The first frame must be {"type": "auth", "token": "<access token>"}: a token in the URL would end up in access logs.
The author of a message is the username from the database, never a value sent by the client.
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from ..config import cors_origins
from ..core.security import RateLimiter, user_for_token
from ..db import get_engine
from ..models import User

router = APIRouter(tags=["Group Chat"])
log = logging.getLogger(__name__)

MAX_CLIENTS = 100
SEND_TIMEOUT_SECONDS = 2
MAX_FRAME_CHARS = 8192
MAX_TEXT_CHARS = 2000
MESSAGES_PER_MINUTE = 30
AUTH_TIMEOUT_SECONDS = 10
CLOSE_UNAUTHORIZED = 4401  # the client refreshes its access token and connects again

# shortcut: one process only, move to Redis pub/sub when the backend runs in several workers.
clients: set[WebSocket] = set()
message_rate_limiter = RateLimiter()


def _load_user(token: str) -> User:
    # A short session: a socket lives for hours and must not hold a database connection.
    with Session(get_engine(), expire_on_commit=False) as db:
        return user_for_token(db, token)


def _is_active(user_id: uuid.UUID) -> bool:
    with Session(get_engine()) as db:
        user = db.get(User, user_id)
        return user is not None and not user.is_deleted


def _parse(raw: str) -> dict:
    """The JSON object of one frame; {} for anything else."""
    if len(raw) > MAX_FRAME_CHARS:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


async def _authenticate(socket: WebSocket) -> User | None:
    try:
        data = _parse(await asyncio.wait_for(socket.receive_text(), AUTH_TIMEOUT_SECONDS))
        if data.get("type") != "auth" or not isinstance(data.get("token"), str):
            return None
        return await run_in_threadpool(_load_user, data["token"])
    except (TimeoutError, HTTPException):
        return None


async def _broadcast(data: dict) -> None:
    for client in tuple(clients):
        try:
            await asyncio.wait_for(client.send_json(data), SEND_TIMEOUT_SECONDS)  # a stuck client must not stall others
        except Exception:  # the connection is gone or too slow; its own handler finishes the cleanup
            clients.discard(client)


async def _error(socket: WebSocket, text: str) -> None:
    await socket.send_json({"type": "error", "text": text})


@router.websocket("/ws/group")
async def group_chat(socket: WebSocket):
    origin = socket.headers.get("origin")
    if origin and origin not in cors_origins()[0]:
        await socket.close(code=1008)
        return
    await socket.accept()
    try:
        user = await _authenticate(socket)
        if user is None:
            await socket.close(code=CLOSE_UNAUTHORIZED)
            return
        if len(clients) >= MAX_CLIENTS:
            await socket.close(code=1013)
            return
        clients.add(socket)
        log.info("group chat: user=%s joined, online=%d", user.user_id, len(clients))
        await _broadcast({"type": "presence", "online": len(clients)})
        while True:
            data = _parse(await socket.receive_text())
            text = data.get("text")
            if data.get("type") != "message" or not isinstance(text, str):
                await _error(socket, "Некорректное сообщение")
            elif not 1 <= len(text.strip()) <= MAX_TEXT_CHARS:
                await _error(socket, f"Текст: от 1 до {MAX_TEXT_CHARS} символов")
            elif message_rate_limiter.hit(str(user.user_id), MESSAGES_PER_MINUTE):
                await _error(socket, "Слишком много сообщений, подождите минуту")
            elif not await run_in_threadpool(_is_active, user.user_id):
                await socket.close(code=CLOSE_UNAUTHORIZED)
                return
            else:
                await _broadcast({
                    "type": "message",
                    "id": str(uuid.uuid4()),
                    "author": user.username,
                    "text": text.strip(),
                    "at": datetime.now(timezone.utc).isoformat(),
                })
    except WebSocketDisconnect:
        pass
    finally:
        if socket in clients:
            clients.discard(socket)
            await _broadcast({"type": "presence", "online": len(clients)})
