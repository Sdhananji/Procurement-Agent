import requests

import app.execution as ex

ORDER = {
    "po_id": 1, "quantity": 386, "unit_price": 2300.0, "total_amount": 887800.0,
    "approved_by": "Tester", "approved_at": "2026-12-11 10:00:00",
    "supplier_id": 2, "supplier_name": "Pacific Sole Traders",
    "supplier_email": "orders@pacificsole.example",
    "sku": "SH-001", "product_name": "Men's Black School Shoes", "branch": "Colombo",
}


class FakeResp:
    def __init__(self, data=None):
        self._data = data or {}

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def setup(monkeypatch, claim=True, order=ORDER):
    results = []
    monkeypatch.setattr(ex.queries, "claim_execution", lambda po_id: claim)
    monkeypatch.setattr(ex.queries, "get_order_for_execution", lambda po_id: order)
    monkeypatch.setattr(ex.queries, "get_order", lambda po_id: {"execution_status": "sent"})
    monkeypatch.setattr(
        ex.queries, "set_execution_result",
        lambda po_id, status, ref=None, error=None: results.append(status),
    )
    monkeypatch.setattr(ex.queries, "log_event", lambda *a, **k: None)
    return results


def test_success_marks_sent(monkeypatch):
    results = setup(monkeypatch)
    monkeypatch.setattr(ex.requests, "post", lambda *a, **k: FakeResp({"messageId": "abc"}))
    assert ex.execute_po(1)["status"] == "sent"
    assert results == ["sent"]


def test_timeout_is_uncertain_not_failed(monkeypatch):
    results = setup(monkeypatch)

    def boom(*a, **k):
        raise requests.Timeout()

    monkeypatch.setattr(ex.requests, "post", boom)
    assert ex.execute_po(1)["status"] == "uncertain"
    assert results == ["uncertain"]


def test_connection_error_is_failed(monkeypatch):
    results = setup(monkeypatch)

    def boom(*a, **k):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(ex.requests, "post", boom)
    assert ex.execute_po(1)["status"] == "failed"
    assert results == ["failed"]


def test_not_claimed_never_posts(monkeypatch):
    setup(monkeypatch, claim=False)

    def must_not_be_called(*a, **k):
        raise AssertionError("post() was called for an order that was already claimed")

    monkeypatch.setattr(ex.requests, "post", must_not_be_called)
    assert ex.execute_po(1)["status"] == "sent"      # reports the existing status only


def test_missing_supplier_email_fails_without_posting(monkeypatch):
    results = setup(monkeypatch, order={**ORDER, "supplier_email": None})

    def must_not_be_called(*a, **k):
        raise AssertionError("post() was called without a supplier email")

    monkeypatch.setattr(ex.requests, "post", must_not_be_called)
    assert ex.execute_po(1)["status"] == "failed"
    assert results == ["failed"]