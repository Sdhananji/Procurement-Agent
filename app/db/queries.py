import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import DATABASE_URL


def _conn():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def get_products() -> list[dict]:
    with _conn() as conn:
        return conn.execute(
            "SELECT id, sku, name FROM products ORDER BY id"
        ).fetchall()


def get_branches() -> list[str]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT branch FROM stock ORDER BY branch"
        ).fetchall()
    return [r["branch"] for r in rows]


def get_stock(product_id: int, branch: str) -> dict | None:
    with _conn() as conn:
        return conn.execute(
            "SELECT quantity, reorder_level FROM stock "
            "WHERE product_id = %s AND branch = %s",
            (product_id, branch),
        ).fetchone()


def create_request(request_text: str, branch: str, requested_by: str = "employee") -> int:
    with _conn() as conn:
        row = conn.execute(
            "INSERT INTO purchase_requests (requested_by, branch, request_text) "
            "VALUES (%s, %s, %s) RETURNING id",
            (requested_by, branch, request_text),
        ).fetchone()
    return row["id"]


def log_event(entity: str, entity_id: int | None, action: str,
              actor: str, details: dict) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO audit_log (entity, entity_id, action, actor, details) "
            "VALUES (%s, %s, %s, %s, %s)",
            (entity, entity_id, action, actor, Jsonb(details)),
        )


def get_quotations(product_id: int) -> list[dict]:
    with _conn() as conn:
        return conn.execute(
            """
            SELECT q.id AS quotation_id,
                   q.supplier_id,
                   s.name AS supplier_name,
                   s.reliability_score::float AS reliability_score,
                   q.unit_price::float AS unit_price,
                   q.delivery_days,
                   q.min_order_qty,
                   q.valid_until::text AS valid_until
            FROM quotations q
            JOIN suppliers s ON s.id = q.supplier_id
            WHERE q.product_id = %s AND q.is_active
            """,
            (product_id,),
        ).fetchall()

def create_purchase_order(request_id: int, supplier_id: int, product_id: int,
                          quantity: int, unit_price: float, total_amount: float,
                          required_approval: str, thread_id: str | None = None) -> int:
    with _conn() as conn:
        row = conn.execute(
            "INSERT INTO purchase_orders (request_id, supplier_id, product_id, quantity, "
            "unit_price, total_amount, required_approval, thread_id) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s, %s) RETURNING id",
            (request_id, supplier_id, product_id, quantity,
             unit_price, total_amount, required_approval, thread_id),
        ).fetchone()
    return row["id"]


def decide_purchase_order(po_id: int, status: str, approver: str,
                          rejection_reason: str | None) -> int:
    """Returns the number of rows changed (0 means it was already decided)."""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE purchase_orders SET status = %s, approved_by = %s, "
            "approved_at = NOW(), rejection_reason = %s "
            "WHERE id = %s AND status = 'pending_approval'",
            (status, approver, rejection_reason, po_id),
        )
        return cur.rowcount

def get_pending_orders() -> list[dict]:
    with _conn() as conn:
        return conn.execute(
            "SELECT id, thread_id FROM purchase_orders "
            "WHERE status = 'pending_approval' AND thread_id IS NOT NULL ORDER BY id"
        ).fetchall()


def get_order(po_id: int) -> dict | None:
    with _conn() as conn:
        return conn.execute(
            "SELECT id, thread_id, status, required_approval, execution_status "
            "FROM purchase_orders WHERE id = %s",
            (po_id,),
        ).fetchone()
    
def claim_execution(po_id: int) -> bool:
    """Atomically move an approved order to 'sending'. Only one caller can win."""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE purchase_orders SET execution_status = 'sending' "
            "WHERE id = %s AND status = 'approved' "
            "AND execution_status IN ('not_sent', 'failed')",
            (po_id,),
        )
        return cur.rowcount == 1


def set_execution_result(po_id: int, status: str, ref: str | None = None,
                         error: str | None = None) -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE purchase_orders SET execution_status = %s, execution_ref = %s, "
            "execution_error = %s, "
            "executed_at = CASE WHEN %s = 'sent' THEN NOW() ELSE executed_at END "
            "WHERE id = %s",
            (status, ref, error, status, po_id),
        )


def get_order_for_execution(po_id: int) -> dict | None:
    with _conn() as conn:
        return conn.execute(
            """
            SELECT po.id AS po_id, po.quantity,
                   po.unit_price::float AS unit_price,
                   po.total_amount::float AS total_amount,
                   po.approved_by, po.approved_at::text AS approved_at,
                   s.id AS supplier_id, s.name AS supplier_name, s.email AS supplier_email,
                   p.sku, p.name AS product_name, r.branch
            FROM purchase_orders po
            JOIN suppliers s ON s.id = po.supplier_id
            JOIN products p ON p.id = po.product_id
            JOIN purchase_requests r ON r.id = po.request_id
            WHERE po.id = %s
            """,
            (po_id,),
        ).fetchone()

def get_suppliers() -> list[dict]:
    with _conn() as conn:
        return conn.execute("SELECT id, name FROM suppliers ORDER BY id").fetchall()


def get_active_prices() -> dict[int, list[float]]:
    """Existing unit prices per product, used to spot implausible new quotations."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT product_id, unit_price::float AS unit_price "
            "FROM quotations WHERE is_active"
        ).fetchall()
    prices: dict[int, list[float]] = {}
    for r in rows:
        prices.setdefault(r["product_id"], []).append(r["unit_price"])
    return prices


def save_quotation(supplier_id: int, product_id: int, unit_price: float,
                   delivery_days: int, min_order_qty: int,
                   valid_until: str | None, source_file: str | None) -> int:
    """Saves the new quotation and retires older ones from the same supplier, atomically."""
    with _conn() as conn:
        conn.execute(
            "UPDATE quotations SET is_active = FALSE "
            "WHERE supplier_id = %s AND product_id = %s AND is_active",
            (supplier_id, product_id),
        )
        row = conn.execute(
            "INSERT INTO quotations (supplier_id, product_id, unit_price, delivery_days, "
            "min_order_qty, valid_until, source_file) "
            "VALUES (%s, %s, %s, %s, %s, %s::date, %s) RETURNING id",
            (supplier_id, product_id, unit_price, delivery_days,
             min_order_qty, valid_until, source_file),
        ).fetchone()
    return row["id"]