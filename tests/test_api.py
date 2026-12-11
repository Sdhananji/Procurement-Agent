from fastapi.testclient import TestClient

from app.api.main import app


def test_health():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_too_short_request_is_rejected():
    with TestClient(app) as client:
        assert client.post("/requests", json={"request_text": "hi"}).status_code == 422


def test_unknown_order_returns_404():
    with TestClient(app) as client:
        r = client.post(
            "/approvals/999999/decision",
            json={"approved": True, "role": "manager", "approver": "Test"},
        )
        assert r.status_code == 404