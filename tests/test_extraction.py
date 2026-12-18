import io
from datetime import date

import pytest
from reportlab.pdfgen import canvas

from app.extraction.quotation import (
    DocumentError, ExtractedQuotation, _number_in_text, pdf_to_text, validate,
)

PRODUCTS = [
    {"id": 1, "sku": "SH-001", "name": "Men's Black School Shoes"},
    {"id": 2, "sku": "SH-002", "name": "Women's Canvas Sneakers"},
]
SUPPLIERS = [
    {"id": 1, "name": "Lanka Footwear Components"},
    {"id": 2, "name": "Pacific Sole Traders"},
]
PRICES = {1: [2500.0, 2300.0, 2625.0]}
TODAY = date(2026, 12, 18)
TEXT = "Unit price: LKR 2,450.00 Minimum order quantity: 100 pairs"


def good(**changes) -> ExtractedQuotation:
    base = dict(supplier_name="Lanka Footwear Components",
                product_name="Men's Black School Shoes", sku="SH-001",
                unit_price=2450.0, currency="LKR", delivery_days=14,
                min_order_qty=100, valid_until="2027-06-30")
    base.update(changes)
    return ExtractedQuotation(**base)


def run(ext, text=TEXT):
    return validate(ext, text, PRODUCTS, SUPPLIERS, PRICES, today=TODAY)


def make_pdf(text: str | None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    if text:
        c.drawString(50, 800, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_clean_quotation_has_no_problems():
    r = run(good())
    assert r["errors"] == [] and r["warnings"] == []
    assert r["supplier_id"] == 1 and r["product_sku_matched"] == "SH-001"


def test_unknown_supplier_is_blocked():
    r = run(good(supplier_name="Sunrise Exports (Pvt) Ltd"))
    assert any("not in the supplier list" in e for e in r["errors"])


def test_missing_delivery_is_blocked():
    r = run(good(delivery_days=None))
    assert any("delivery" in e.lower() for e in r["errors"])


def test_expired_quotation_is_blocked():
    r = run(good(valid_until="2026-01-31"))
    assert any("expired" in e for e in r["errors"])


def test_usd_is_blocked():
    r = run(good(currency="USD"))
    assert any("USD" in e for e in r["errors"])


def test_rs_means_lkr():
    r = run(good(currency="Rs."))
    assert r["errors"] == [] and r["currency"] == "LKR"


def test_price_not_in_document_is_warned():
    r = run(good(), text="Unit price: LKR 1,999.00 Minimum order quantity: 100 pairs")
    assert any("does not appear" in w for w in r["warnings"])


def test_price_outlier_is_warned():
    r = run(good(unit_price=8.5), text="Unit price 8.50 Minimum order quantity: 100 pairs")
    assert any("far from existing" in w for w in r["warnings"])


def test_invalid_date_is_blocked():
    r = run(good(valid_until="31/12/2027"))
    assert any("not a valid date" in e for e in r["errors"])


def test_number_in_text():
    assert _number_in_text(2450.0, "Price: Rs 2,450.00 per pair")
    assert _number_in_text(2450.0, "Price: 2450")
    assert not _number_in_text(2450.0, "Price: 12450")
    assert not _number_in_text(100.0, "Quantity: 1000")


def test_non_pdf_is_rejected():
    with pytest.raises(DocumentError):
        pdf_to_text(b"this is not a pdf")


def test_reads_text_from_pdf():
    text = pdf_to_text(make_pdf("Unit price: LKR 2,450.00 for Men's Black School Shoes"))
    assert "2,450.00" in text


def test_blank_pdf_is_rejected():
    with pytest.raises(DocumentError):
        pdf_to_text(make_pdf(None))