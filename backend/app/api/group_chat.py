"""Group WebSocket broadcast for online users only (Sprint 5)."""

import asyncio
import json
import time
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..config import cors_origins

router = APIRouter(tags=["Group Chat"])


class ConnectionManager:
    def __init__(self):
        self.clients = set()
        self.lock = asyncio.Lock()

    async def connect(self, socket: WebSocket):
        async with self.lock:
            if len(self.clients) >= 100:
                await socket.close(code=1013)
                return False
            await socket.accept()
            self.clients.add(socket)
        await self.broadcast({"type": "presence", "online": len(self.clients)})
        return True

    async def disconnect(self, socket: WebSocket):
        async with self.lock:
            self.clients.discard(socket)
        await self.broadcast({"type": "presence", "online": len(self.clients)})

    async def broadcast(self, data: dict):
        async with self.lock:
            clients = tuple(self.clients)
        failed = []
        for client in clients:
            try:
                await asyncio.wait_for(client.send_json(data), timeout=2)
            except Exception:
                failed.append(client)
        if failed:
            async with self.lock:
                for client in failed:
                    self.clients.discard(client)


connections = ConnectionManager()


@router.websocket("/ws/group")
async def group_chat(socket: WebSocket):
    origin = socket.headers.get("origin")
    allowed, _ = cors_origins()
    if origin not in allowed:
        await socket.close(code=1008)
        return
    name = "Гость " + uuid4().hex[:10]
    if not await connections.connect(socket):
        return
    try:
        await socket.send_json({"type": "welcome", "author": name})
        last = 0.0
        while True:
            frame = await socket.receive()
            if frame["type"] == "websocket.disconnect":
                return
            raw = frame.get("text")
            if raw is None or time.monotonic() - last < 0.25 or socket not in connections.clients:
                await socket.close(code=1008)
                return
            last = time.monotonic()
            if len(raw) > 8192:
                await socket.send_json({"type": "error", "text": "Слишком длинное сообщение"})
                continue
            try:
                data = json.loads(raw)
            except (ValueError, RecursionError):
                await socket.send_json({"type": "error", "text": "Некорректный JSON"})
                continue
            if not isinstance(data, dict) or data.get("type") != "message":
                await socket.send_json({"type": "error", "text": "Неизвестный тип сообщения"})
                continue
            text = data.get("text")
            if not isinstance(text, str) or not text.strip() or len(text.strip()) > 2000:
                await socket.send_json({"type": "error", "text": "Текст: от 1 до 2000 символов"})
                continue
            await connections.broadcast(
                {
                    "type": "message",
                    "id": str(uuid4()),
                    "author": name,
                    "text": text.strip(),
                    "at": datetime.now(timezone.utc).isoformat(),
                }
            )
    except WebSocketDisconnect:
        pass
    finally:
        await connections.disconnect(socket)
