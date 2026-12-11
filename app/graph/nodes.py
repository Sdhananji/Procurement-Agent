from pydantic import BaseModel, Field
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.runnables import RunnableConfig

from app.config import GEMINI_MODEL
from app.db import queries
from app.graph.state import ProcurementState
import json
from app.scoring import rank_quotations

from typing import Literal

from langgraph.types import interrupt

from app.policy import minimum_approval_level, stricter, can_approve
from app.rag.retriever import search_policy

from app.llm import get_llm, structured

llm = get_llm()


class ParsedRequest(BaseModel):
    sku: str | None = Field(None, description="SKU chosen from the catalog, or null")
    quantity: int | None = Field(None, description="Number of pairs requested, or null")
    branch: str | None = Field(None, description="Branch name from the list, or null")
    needs_clarification: bool = Field(
        description="True if product, quantity or branch is missing or ambiguous"
    )
    clarification_question: str | None = Field(
        None, description="One short question to ask the employee, if needed"
    )


parser = structured(llm, ParsedRequest)


def intake_node(state: ProcurementState) -> dict:
    products = queries.get_products()
    branches = queries.get_branches()

    catalog = "\n".join(f"- {p['sku']}: {p['name']}" for p in products)
    prompt = f"""You extract details from an employee's purchase request.

Product catalog:
{catalog}

Branches: {", ".join(branches)}

Rules:
- Choose the sku ONLY from the catalog above.
- If the product, quantity or branch is missing or unclear, set
  needs_clarification to true and ask one short question. Do not guess.

Request: {state["request_text"]}"""

    parsed = parser.invoke(prompt)

    # Never trust LLM output blindly: validate it with code.
    product = next((p for p in products if p["sku"] == parsed.sku), None)
    valid = (
        product is not None
        and parsed.branch in branches
        and parsed.quantity is not None
        and parsed.quantity > 0
    )

    if parsed.needs_clarification or not valid:
        question = parsed.clarification_question or (
            "Please tell me the product, quantity and branch."
        )
        return {"needs_clarification": True, "message": question}

    request_id = queries.create_request(state["request_text"], parsed.branch)
    queries.log_event(
        "purchase_request", request_id, "request_parsed", "intake_node",
        {"sku": parsed.sku, "quantity": parsed.quantity, "branch": parsed.branch},
    )

    return {
        "request_id": request_id,
        "sku": product["sku"],
        "product_id": product["id"],
        "product_name": product["name"],
        "quantity_requested": parsed.quantity,
        "branch": parsed.branch,
        "needs_clarification": False,
    }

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


def _as_text(content) -> str:
    """Gemini sometimes returns a list of content blocks instead of a plain string."""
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
        {"weights_used": "see config", "ranked": ranked, "rejected": rejected},
    )
    return {
        "quotations": quotations,
        "ranked_quotes": ranked,
        "recommended_supplier": best,
        "needs_human_review": False,
    }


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

    text = _as_text(llm.invoke(prompt).content)
    return {"recommendation_text": text, "message": text}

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

    # The LLM reads the policy; code guarantees the bar can never be lowered.
    floor = minimum_approval_level(total, best["reliability_score"])
    final_level = stricter(assessment.required_approval_level, floor)

    result = {
        "required_approval_level": final_level,
        "llm_level": assessment.required_approval_level,
        "code_floor": floor,
        "clauses_retrieved": [c["clause_id"] for c in clauses],
        "applicable_clauses": assessment.applicable_clauses,
        "warnings": assessment.warnings,
    }
    queries.log_event("purchase_request", state["request_id"],
                      "policy_checked", "policy_check_node", result)
    return {"policy_result": result}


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
        thread_id = thread_id,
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
        text = f"PO #{po['id']} approved by {approver}. Ready for execution."
    else:
        text = f"PO #{po['id']} rejected by {approver}. Reason: {comment or 'none given'}."
    return {"message": text, "purchase_order": {**po, "status": status}}