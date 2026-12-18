from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from app.graph.state import ProcurementState
from app.graph.nodes import (
    intake_node, stock_check_node, compare_node, explain_node,
    policy_check_node, draft_po_node, approval_node, finalise_node, execute_node
)


def after_intake(state: ProcurementState) -> str:
    return "end" if state.get("needs_clarification") else "stock_check"


def after_stock(state: ProcurementState) -> str:
    return "compare" if state["quantity_to_order"] > 0 else "end"


def after_compare(state: ProcurementState) -> str:
    return "end" if state.get("needs_human_review") else "explain"

def after_finalise(state: ProcurementState) -> str:
    return "execute" if state.get("approval_status") == "approved" else "end"


def build_graph(checkpointer = None):
    graph = StateGraph(ProcurementState)

    graph.add_node("intake", intake_node)
    graph.add_node("stock_check", stock_check_node)
    graph.add_node("compare", compare_node)
    graph.add_node("explain", explain_node)
    graph.add_node("policy_check", policy_check_node)
    graph.add_node("draft_po", draft_po_node)
    graph.add_node("approval", approval_node)
    graph.add_node("finalise", finalise_node)

    graph.add_edge(START, "intake")
    graph.add_conditional_edges(
        "intake", after_intake, {"stock_check": "stock_check", "end": END}
    )
    graph.add_conditional_edges(
        "stock_check", after_stock, {"compare": "compare", "end": END}
    )
    graph.add_conditional_edges(
        "compare", after_compare, {"explain": "explain", "end": END}
    )
    graph.add_edge("explain", END)

    graph.add_edge("explain", "policy_check")
    graph.add_edge("policy_check", "draft_po")
    graph.add_edge("draft_po", "approval")
    graph.add_edge("approval", "finalise")
    graph.add_node("execute", execute_node)
    graph.add_conditional_edges(
        "finalise", after_finalise, {"execute": "execute", "end": END}
    )
    graph.add_edge("execute", END)

    return graph.compile(checkpointer= checkpointer or MemorySaver())    
    