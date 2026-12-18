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

def test_non_pdf_upload_is_rejected():
    with TestClient(app) as client:
        r = client.post("/quotations/extract",
                        files={"file": ("notes.txt", b"hello", "text/plain")})
        assert r.status_code == 415


def test_negative_price_is_rejected():
    with TestClient(app) as client:
        r = client.post("/quotations", json={
            "supplier_id": 1, "product_id": 1, "unit_price": -5,
            "delivery_days": 10, "confirmed_by": "Tester"})
        assert r.status_code == 422