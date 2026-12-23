import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.main import app


def test_origin_and_identity():
    client = TestClient(app)
    for headers in ({}, {"origin": "https://evil.example"}):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/group", headers=headers):
            pass
    with client.websocket_connect("/ws/group?name=admin", headers={"origin": "http://localhost:3000"}) as ws:
        assert ws.receive_json()["online"] == 1
        name = ws.receive_json()["author"]
        assert name != "admin"
        ws.send_json({"type": "message", "text": "test"})
        assert ws.receive_json()["author"] == name
