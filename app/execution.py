import requests

from app.config import N8N_WEBHOOK_URL, N8N_WEBHOOK_SECRET, EXECUTION_TIMEOUT
from app.db import queries


def execute_po(po_id: int) -> dict:
    """Send an approved PO to n8n. Never raises, and never sends the same PO twice."""
    if not queries.claim_execution(po_id):
        order = queries.get_order(po_id)
        status = order["execution_status"] if order else "unknown"
        return {"status": status,
                "message": f"PO #{po_id} was not sent now (execution status: {status})."}

    order = queries.get_order_for_execution(po_id)
    if not order or not order["supplier_email"]:
        queries.set_execution_result(po_id, "failed", error="Supplier has no email address")
        queries.log_event("purchase_order", po_id, "po_execution_failed",
                          "execute_node", {"error": "no supplier email"})
        return {"status": "failed",
                "message": f"PO #{po_id} approved, but the supplier has no email address."}

    payload = {
        "idempotency_key": f"po-{po_id}",
        "po_id": po_id,
        "supplier": {"id": order["supplier_id"], "name": order["supplier_name"],
                     "email": order["supplier_email"]},
        "product": {"sku": order["sku"], "name": order["product_name"]},
        "quantity": order["quantity"],
        "unit_price": order["unit_price"],
        "total_amount": order["total_amount"],
        "currency": "LKR",
        "deliver_to_branch": order["branch"],
        "approved_by": order["approved_by"],
        "approved_at": order["approved_at"],
    }
    headers = {"X-Webhook-Secret": N8N_WEBHOOK_SECRET or "",
               "Idempotency-Key": f"po-{po_id}"}

    try:
        resp = requests.post(N8N_WEBHOOK_URL, json=payload, headers=headers,
                             timeout=EXECUTION_TIMEOUT)
        resp.raise_for_status()
    except requests.Timeout:
        # No answer in time: the email MAY have been sent. Do not allow an automatic retry.
        queries.set_execution_result(po_id, "uncertain",
                                     error="n8n did not answer in time")
        queries.log_event("purchase_order", po_id, "po_execution_uncertain",
                          "execute_node", {})
        return {"status": "uncertain",
                "message": f"PO #{po_id} approved. n8n did not answer in time, so please "
                           "check whether the supplier received it before retrying."}
    except requests.RequestException as e:
        # Connection refused, 4xx, 5xx: the order was definitely not delivered.
        queries.set_execution_result(po_id, "failed", error=str(e)[:300])
        queries.log_event("purchase_order", po_id, "po_execution_failed",
                          "execute_node", {"error": str(e)[:300]})
        return {"status": "failed",
                "message": f"PO #{po_id} approved, but sending to the supplier failed. "
                           "It can be retried."}

    try:
        ref = str(resp.json().get("messageId") or "n8n-ok")
    except ValueError:
        ref = "n8n-ok"

    queries.set_execution_result(po_id, "sent", ref=ref)
    queries.log_event("purchase_order", po_id, "po_executed", "execute_node",
                      {"reference": ref, "supplier": order["supplier_name"]})
    return {"status": "sent",
            "message": f"PO #{po_id} approved and sent to {order['supplier_name']}."}