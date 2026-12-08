import uuid

from langgraph.types import Command

from app.graph.builder import build_graph

app = build_graph()


def ask_manager(payload: dict) -> dict:
    print("\n--- APPROVAL NEEDED ---")
    print(f"PO #{payload['po_id']}: {payload['quantity']} x {payload['product']} "
          f"for {payload['branch']}")
    print(f"Supplier : {payload['supplier']}  (Rs {payload['unit_price']}/pair)")
    print(f"Total    : Rs {payload['total_cost']:,.2f}")
    print(f"Needs    : {payload['required_approval_level']}")
    print(f"Clauses  : {payload['cited_clauses']}")
    for w in payload["warnings"]:
        print(f"WARNING  : {w}")
    print(f"Why      : {payload['recommendation']}")

    choice = input("Decision [a=approve / r=reject]: ").strip().lower()
    return {
        "approved": choice == "a",
        "role": input("Your role [manager / finance_manager / director]: ").strip().lower(),
        "approver": input("Your name: ").strip() or "anonymous",
        "comment": input("Comment (optional): ").strip(),
    }


def run(text: str) -> None:
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    result = app.invoke({"request_text": text}, config)

    snapshot = app.get_state(config)
    if snapshot.next:                                   # the graph is paused
        payload = snapshot.tasks[0].interrupts[0].value
        result = app.invoke(Command(resume=ask_manager(payload)), config)

    print("\nRESULT:", result["message"])


if __name__ == "__main__":
    print("Type a purchase request (or 'quit').")
    while True:
        text = input("\nRequest> ").strip()
        if text.lower() in {"quit", "q", ""}:
            break
        run(text)