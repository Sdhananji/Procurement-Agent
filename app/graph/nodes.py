import difflib
import json
from typing import Literal

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from app.config import MIN_RELIABILITY, SCORING_WEIGHTS
from app.db import queries
from app.execution import execute_po
from app.graph.state import ProcurementState
from app.llm import get_llm, structured
from app.policy import can_approve, minimum_approval_level, stricter
from app.rag.retriever import search_policy
from app.scoring import rank_quotations

MAX_DELIVERY_DAYS = 21  # policy clause P3

llm = get_llm()


# --------------------------------------------------------------------------
# Intake: free text -> structured request (LLM proposes, code verifies)
# --------------------------------------------------------------------------

class ParsedRequest(BaseModel):
    product_text: str | None = Field(
        None, description="The product exactly as the employee wrote it, e.g. "
                          "\"Men's Black School Shoes\". Null if no product is mentioned"
    )
    sku: str | None = Field(
        None, description="SKU from the catalog ONLY if certain, otherwise null. Never invent one"
    )
    quantity: int | None = Field(None, description="Number of pairs requested, or null")
    branch: str | None = Field(None, description="Branch name from the list, or null")
    needs_clarification: bool = Field(
        description="True if product, quantity or branch is missing or ambiguous"
    )
    clarification_question: str | None = Field(
        None, description="One short question to ask the employee, if needed"
    )


parser = structured(llm, ParsedRequest)


def _match_product(products: list[dict], sku: str | None, text: str | None):
    """Returns (product, options). product is set only when exactly one item matches."""
    # 1. An exact SKU or exact product name wins
    for value in (sku, text):
        key = (value or "").strip().lower()
        if not key:
            continue
        for p in products:
            if key in (p["sku"].lower(), p["name"].lower()):
                return p, []

    key = (text or "").strip().lower()
    if not key:
        return None, []

    # 2. Partial name match: "black school shoes" matches "Men's Black School Shoes"
    hits = [p for p in products
            if key in p["name"].lower() or p["name"].lower() in key]
    if len(hits) == 1:
        return hits[0], []
    if len(hits) > 1:                       # e.g. just "shoes": ask which one
        return None, hits

    # 3. Close spelling: tolerates small typos
    names = {p["name"].lower(): p for p in products}
    close = difflib.get_close_matches(key, list(names), n=1, cutoff=0.75)
    return (names[close[0]], []) if close else (None, [])


def _match_branch(branches: list[str], value: str | None) -> str | None:
    if not value:
        return None
    key = value.strip().lower()
    for b in branches:
        if b.lower() == key or b.lower() in key:   # "Colombo branch" still matches
            return b
    return None


def intake_node(state: ProcurementState) -> dict:
    products = queries.get_products()
    branches = queries.get_branches()

    catalog = "\n".join(f"- {p['sku']}: {p['name']}" for p in products)
    prompt = f"""You extract details from an employee's purchase request.

Product catalog:
{catalog}

Branches: {", ".join(branches)}

Rules:
- product_text: copy the product words from the request exactly as the employee wrote them.
  Employees do not know SKU codes, so never ask for one.
- sku: fill it ONLY if the product clearly matches a catalog item above, using the exact code
  from the catalog. If unsure, leave it null. Never invent a code.
- Choose the branch ONLY from the branch list above.
- Set needs_clarification to true ONLY if the product, quantity or branch is missing.

Request: {state["request_text"]}"""

    parsed = parser.invoke(prompt)

    # Never trust LLM output blindly: validate it with code.
    product, options = _match_product(products, parsed.sku, parsed.product_text)
    branch = _match_branch(branches, parsed.branch)
    quantity_ok = parsed.quantity is not None and parsed.quantity > 0

    missing = []
    if product is None:
        if options:
            names = ", ".join(p["name"] for p in options)
            missing.append(f"which product (did you mean: {names}?)")
        else:
            missing.append("which product (for example 'Men's Black School Shoes')")
    if not quantity_ok:
        missing.append("how many pairs")
    if branch is None:
        missing.append(f"which branch ({', '.join(branches)})")

    if missing:
        return {
            "needs_clarification": True,
            "message": "Please tell me " + ", ".join(missing) + ".",
        }

    request_id = queries.create_request(state["request_text"], branch)
    queries.log_event(
        "purchase_request", request_id, "request_parsed", "intake_node",
        {"sku": product["sku"], "quantity": parsed.quantity, "branch": branch},
    )

    return {
        "request_id": request_id,
        "sku": product["sku"],
        "product_id": product["id"],
        "product_name": product["name"],
        "quantity_requested": parsed.quantity,
        "branch": branch,
        "needs_clarification": False,
    }


# --------------------------------------------------------------------------
# Stock check: plain database lookup and arithmetic
# --------------------------------------------------------------------------

def stock_check_node(state: ProcurementState) -> dict:
    row = queries.get_stock(state["product_id"], state["branch"])
    available = row["quantity"] if row else 0
    to_order = max(state["quantity_requested"] - available, 0)

    queries.log_event(
        "purchase_request", state["request_id"], "stock_checked", "stock_check_node",
        {"available": available, "requested": state["quantity_requested"],
         "to_order": to_order},
    )

    if to_order == 0:
        message = f"{available} pairs already in stock at {state['branch']}. No purchase needed."
    else:
        message = (f"{available} in stock at {state['branch']}; "
                   f"need to order {to_order} more pairs.")

    return {"stock_available": available, "quantity_to_order": to_order,
            "message": message}


# --------------------------------------------------------------------------
# Compare: deterministic scoring (no LLM)
# --------------------------------------------------------------------------

def _as_text(content) -> str:
    """Some models return a list of content blocks instead of a plain string."""
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "") if isinstance(part, dict) else str(part)
        for part in content
    )


def compare_node(state: ProcurementState) -> dict:
    quotations = queries.get_quotations(state["product_id"])
    ranked, rejected = rank_quotations(quotations, state["quantity_to_order"])

    if not ranked:
        reasons = "; ".join(f"{r['supplier_name']}: {r['reason']}" for r in rejected)
        queries.log_event(
            "purchase_request", state["request_id"], "no_eligible_supplier",
            "compare_node", {"rejected": rejected},
        )
        return {
            "quotations": quotations,
            "ranked_quotes": [],
            "needs_human_review": True,
            "message": "No supplier can fulfil this order automatically, "
                       f"so it needs a human buyer. ({reasons})",
        }

    best = ranked[0]
    queries.log_event(
        "purchase_request", state["request_id"], "suppliers_ranked", "compare_node",
        {"weights_used": SCORING_WEIGHTS, "ranked": ranked, "rejected": rejected},
    )
    return {
        "quotations": quotations,
        "ranked_quotes": ranked,
        "recommended_supplier": best,
        "needs_human_review": False,
    }


# --------------------------------------------------------------------------
# Explain: the LLM only turns an already-made decision into plain language
# --------------------------------------------------------------------------

def _fallback_explanation(state: ProcurementState) -> str:
    best = state["recommended_supplier"]
    return (f"Recommended: {best['supplier_name']} at Rs {best['unit_price']:,.2f} per pair, "
            f"{best['delivery_days']} days delivery, total Rs {best['total_cost']:,.2f} "
            f"(score {best['total_score']}).")


def explain_node(state: ProcurementState) -> dict:
    ranked = state["ranked_quotes"]
    best = state["recommended_supplier"]

    prompt = f"""You are explaining a procurement recommendation to a manager.

Product: {state['product_name']}
Quantity to order: {state['quantity_to_order']} pairs for {state['branch']}
Recommended supplier: {best['supplier_name']}

Ranked options with their scores (already calculated, do not recalculate):
{json.dumps(ranked, indent=2, default=str)}

Write at most 4 sentences in plain business English:
- Say which supplier is recommended and why, using the given numbers only.
- Mention one trade-off versus the runner-up if there is one.
Do not invent any figure that is not in the data above."""

    try:
        text = _as_text(llm.invoke(prompt).content)
    except Exception:
        # The explanation is a nice-to-have: a model outage must not stop the order.
        text = _fallback_explanation(state)
    return {"recommendation_text": text, "message": text}


# --------------------------------------------------------------------------
# Policy check: RAG reads the policy, code guarantees the bar is never lowered
# --------------------------------------------------------------------------

class PolicyAssessment(BaseModel):
    required_approval_level: Literal["manager", "finance_manager", "director"] = Field(
        description="Lowest approval level the policy allows for this order"
    )
    applicable_clauses: list[str] = Field(
        description="IDs of the policy clauses that apply, e.g. ['P1', 'P2']"
    )
    warnings: list[str] = Field(
        description="Short warnings the approver should see; empty list if none"
    )


policy_parser = structured(llm, PolicyAssessment)


def policy_check_node(state: ProcurementState) -> dict:
    best = state["recommended_supplier"]
    total = best["total_cost"]

    question = (
        f"Approval rules and supplier conditions for a purchase order worth "
        f"Rs {total:,.0f} from a supplier with reliability {best['reliability_score']} "
        f"and delivery in {best['delivery_days']} days"
    )
    clauses = search_policy(question, k=4)
    policy_text = "\n\n".join(c["text"] for c in clauses)

    prompt = f"""You check a purchase order against company policy.

Policy clauses (the ONLY rules you may use):
{policy_text}

Purchase order facts:
- Product: {state['product_name']}
- Quantity: {state['quantity_to_order']} pairs for {state['branch']}
- Supplier: {best['supplier_name']}
- Supplier reliability score: {best['reliability_score']}
- Delivery time: {best['delivery_days']} days
- Total value: Rs {total:,.2f}

Decide the lowest approval level the policy requires, list the clause IDs that
apply, and list short warnings the approver should see.
Use only the clauses above. Do not invent rules."""

    assessment = policy_parser.invoke(prompt)

    # The LLM reads the policy; code guarantees the approval bar can never be lowered.
    floor = minimum_approval_level(total, best["reliability_score"])
    final_level = stricter(assessment.required_approval_level, floor)

    # Required warnings come from code too, so a weak model cannot skip them.
    code_warnings: list[str] = []
    covered: set[str] = {"P1"}
    if best["reliability_score"] < MIN_RELIABILITY:
        code_warnings.append(
            f"Supplier reliability is {best['reliability_score']}, "
            f"below {MIN_RELIABILITY} (policy P2)."
        )
        covered.add("P2")
    if best["delivery_days"] > MAX_DELIVERY_DAYS:
        code_warnings.append(
            f"Delivery takes {best['delivery_days']} days, "
            f"over the {MAX_DELIVERY_DAYS}-day limit (policy P3)."
        )
        covered.add("P3")

    # Keep the model's extra warnings unless they just repeat a code warning.
    extra = [w for w in assessment.warnings
             if not any(clause in w for clause in ("P2", "P3") if clause in covered)]
    warnings = code_warnings + extra
    applicable = sorted(set(assessment.applicable_clauses) | covered)

    result = {
        "required_approval_level": final_level,
        "llm_level": assessment.required_approval_level,
        "code_floor": floor,
        "clauses_retrieved": [c["clause_id"] for c in clauses],
        "applicable_clauses": applicable,
        "warnings": warnings,
    }
    queries.log_event("purchase_request", state["request_id"],
                      "policy_checked", "policy_check_node", result)
    return {"policy_result": result}


# --------------------------------------------------------------------------
# Draft PO: creates the order once, before the approval pause
# --------------------------------------------------------------------------

def draft_po_node(state: ProcurementState, config: RunnableConfig) -> dict:
    best = state["recommended_supplier"]
    level = state["policy_result"]["required_approval_level"]
    thread_id = config["configurable"]["thread_id"]

    po_id = queries.create_purchase_order(
        request_id=state["request_id"],
        supplier_id=best["supplier_id"],
        product_id=state["product_id"],
        quantity=state["quantity_to_order"],
        unit_price=best["unit_price"],
        total_amount=best["total_cost"],
        required_approval=level,
        thread_id=thread_id,
    )
    queries.log_event("purchase_order", po_id, "po_drafted", "draft_po_node",
                      {"supplier": best["supplier_name"], "total": best["total_cost"],
                       "required_approval": level})

    return {"purchase_order": {
        "id": po_id,
        "supplier": best["supplier_name"],
        "quantity": state["quantity_to_order"],
        "unit_price": best["unit_price"],
        "total_cost": best["total_cost"],
        "required_approval": level,
        "status": "pending_approval",
    }}


# --------------------------------------------------------------------------
# Approval: the graph pauses here until a human decides
# --------------------------------------------------------------------------

def approval_node(state: ProcurementState) -> dict:
    po = state["purchase_order"]
    policy = state["policy_result"]
    needed = policy["required_approval_level"]

    # The graph PAUSES here. Nothing below runs until a human resumes it.
    decision = interrupt({
        "po_id": po["id"],
        "product": state["product_name"],
        "branch": state["branch"],
        "quantity": po["quantity"],
        "supplier": po["supplier"],
        "unit_price": po["unit_price"],
        "total_cost": po["total_cost"],
        "required_approval_level": needed,
        "warnings": policy["warnings"],
        "cited_clauses": policy["applicable_clauses"],
        "recommendation": state.get("recommendation_text", ""),
    })

    role = str(decision.get("role", "")).lower()
    if decision.get("approved") and not can_approve(role, needed):
        return {
            "approval_status": "insufficient_authority",
            "decision": decision,
            "message": f"A {role or 'unknown'} cannot approve this order. "
                       f"It needs {needed}. The PO stays pending.",
        }
    return {
        "approval_status": "approved" if decision.get("approved") else "rejected",
        "decision": decision,
    }


# --------------------------------------------------------------------------
# Finalise: the only place a PO status changes to approved or rejected
# --------------------------------------------------------------------------

def finalise_node(state: ProcurementState) -> dict:
    status = state["approval_status"]
    po = state["purchase_order"]
    decision = state.get("decision", {})
    approver = decision.get("approver", "unknown")
    comment = decision.get("comment") or None

    if status == "insufficient_authority":
        queries.log_event("purchase_order", po["id"], "approval_refused", approver,
                          {"role": decision.get("role"), "needed": po["required_approval"]})
        return {}   # message was already set by approval_node

    changed = queries.decide_purchase_order(
        po["id"], status, approver, comment if status == "rejected" else None
    )
    if not changed:
        return {"message": f"PO #{po['id']} was already decided. No change made."}

    queries.log_event("purchase_order", po["id"], f"po_{status}", approver,
                      {"comment": comment})

    if status == "approved":
        text = f"PO #{po['id']} approved by {approver}."
    else:
        text = f"PO #{po['id']} rejected by {approver}. Reason: {comment or 'none given'}."
    return {"message": text, "purchase_order": {**po, "status": status}}


# --------------------------------------------------------------------------
# Execute: send the approved PO to n8n (idempotent, never raises)
# --------------------------------------------------------------------------

def execute_node(state: ProcurementState) -> dict:
    po = state["purchase_order"]
    result = execute_po(po["id"])
    base = state.get("message", "")
    return {
        "message": f"{base} {result['message']}".strip(),
        "purchase_order": {**po, "execution_status": result["status"]},
    }