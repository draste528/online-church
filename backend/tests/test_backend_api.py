from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_chat_message():
    res = client.post("/api/v1/chats/messages", json={"content": "Мир вам"})
    assert res.status_code == 200 and res.json()["reply"]


def test_chat_rejects_empty_message():
    assert client.post("/api/v1/chats/messages", json={"content": ""}).status_code == 422


def test_swagger_describes_access_errors():
    """Every operation with a Bearer lock documents 401, every operation answers with a description."""
    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            assert operation.get("description"), f"{method} {path}"
            if operation.get("security"):
                assert "401" in operation["responses"], f"{method} {path}"
