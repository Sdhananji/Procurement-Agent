from typing import TypedDict


class ProcurementState(TypedDict, total=False):
    # Input
    request_text: str

    # Filled by the intake node
    request_id: int
    sku: str
    product_id: int
    product_name: str
    quantity_requested: int
    branch: str
    needs_clarification: bool

    # Filled by the stock check node
    stock_available: int
    quantity_to_order: int

    # Filled by the compare node
    quotations: list
    ranked_quotes: list
    recommended_supplier: dict
    needs_human_review: bool

    # Filled by the explain node
    recommendation_text: str

    # Filled by the policy check node
    policy_result: dict

    # Filled by the draft PO and approval nodes
    purchase_order: dict
    decision: dict
    approval_status: str

    # Human-readable status for the user
    message: str