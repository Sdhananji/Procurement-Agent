import difflib


def match_product(products: list[dict], sku: str | None, text: str | None):
    """Returns (product, options). product is set only when exactly one item matches."""
    for value in (sku, text):                        # exact SKU or exact name wins
        key = (value or "").strip().lower()
        if not key:
            continue
        for p in products:
            if key in (p["sku"].lower(), p["name"].lower()):
                return p, []

    key = (text or "").strip().lower()
    if not key:
        return None, []

    hits = [p for p in products
            if key in p["name"].lower() or p["name"].lower() in key]
    if len(hits) == 1:
        return hits[0], []
    if len(hits) > 1:
        return None, hits

    names = {p["name"].lower(): p for p in products}
    close = difflib.get_close_matches(key, list(names), n=1, cutoff=0.75)
    return (names[close[0]], []) if close else (None, [])


def match_branch(branches: list[str], value: str | None) -> str | None:
    if not value:
        return None
    key = value.strip().lower()
    for b in branches:
        if b.lower() == key or b.lower() in key:
            return b
    return None


def match_supplier(suppliers: list[dict], name: str | None) -> dict | None:
    key = (name or "").strip().lower()
    if not key:
        return None
    for s in suppliers:
        if key == s["name"].lower():
            return s
    hits = [s for s in suppliers
            if s["name"].lower() in key or key in s["name"].lower()]
    if len(hits) == 1:
        return hits[0]
    names = {s["name"].lower(): s for s in suppliers}
    close = difflib.get_close_matches(key, list(names), n=1, cutoff=0.8)
    return names[close[0]] if close else None