import logging
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from app.config import DATABASE_URL
from app.db import queries
from app.graph.builder import build_graph
from app.policy import can_approve
from app.execution import execute_po

log = logging.getLogger("procurement")


class NewRequest(BaseModel):
    request_text: str = Field(min_length=3, max_length=500)


class Decision(BaseModel):
    approved: bool
    role: Literal["manager", "finance_manager", "director"]
    approver: str = Field(min_length=1, max_length=80)
    comment: str | None = Field(None, max_length=500)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = ConnectionPool(
        conninfo=DATABASE_URL,
        max_size=10,
        open=True,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    checkpointer = PostgresSaver(pool)
    checkpointer.setup()                       # creates the checkpoint tables if missing
    app.state.graph = build_graph(checkpointer)
    yield
    pool.close()


app = FastAPI(title="Procurement Agent API", lifespan=lifespan)


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _pending_payload(graph, thread_id: str) -> dict | None:
    """The details shown to the approver, if this thread is waiting for a decision."""
    snap = graph.get_state(_config(thread_id))
    if snap.next and snap.tasks and snap.tasks[0].interrupts:
        return snap.tasks[0].interrupts[0].value
    return None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/requests")
def submit_request(body: NewRequest):
    graph = app.state.graph
    thread_id = str(uuid.uuid4())
    try:
        result = graph.invoke(
            {"request_text": body.request_text.strip()}, _config(thread_id)
        )
    except Exception:
        log.exception("Agent run failed")
        raise HTTPException(
            502, "The agent could not process this request right now. Please try again."
        )

    payload = _pending_payload(graph, thread_id)
    if payload:
        return {
            "status": "pending_approval",
            "po_id": payload["po_id"],
            "required_approval": payload["required_approval_level"],
            "message": payload["recommendation"],
        }
    if result.get("needs_clarification"):
        status = "needs_clarification"
    elif result.get("needs_human_review"):
        status = "needs_human_review"
    elif result.get("quantity_to_order") == 0:
        status = "no_purchase_needed"
    else:
        status = "completed"
    return {"status": status, "message": result.get("message", "")}


@app.get("/approvals")
def list_approvals():
    graph = app.state.graph
    items = []
    for row in queries.get_pending_orders():
        payload = _pending_payload(graph, row["thread_id"])
        if payload:
            items.append(payload)
    return items


@app.post("/approvals/{po_id}/decision")
def decide(po_id: int, body: Decision):
    graph = app.state.graph
    order = queries.get_order(po_id)

    if not order or not order["thread_id"]:
        raise HTTPException(404, "Purchase order not found.")
    if order["status"] != "pending_approval":
        raise HTTPException(409, f"PO #{po_id} was already decided ({order['status']}).")
    if not body.approved and not (body.comment and body.comment.strip()):
        raise HTTPException(422, "A rejection needs a reason (policy P5).")
    if body.approved and not can_approve(body.role, order["required_approval"]):
        raise HTTPException(
            403, f"A {body.role} cannot approve this order. It needs {order['required_approval']}."
        )
    if not _pending_payload(graph, order["thread_id"]):
        raise HTTPException(409, "This order is not waiting for approval.")

    result = graph.invoke(Command(resume=body.model_dump()), _config(order["thread_id"]))
    final = queries.get_order(po_id)
    return {"po_id": po_id, "status": final["status"],
            "execution_status": final["execution_status"],
            "message": result.get("message", "")}

@app.post("/orders/{po_id}/execute")
def retry_execution(po_id: int):
    order = queries.get_order(po_id)
    if not order:
        raise HTTPException(404, "Purchase order not found.")
    if order["status"] != "approved":
        raise HTTPException(409, f"PO #{po_id} is {order['status']}, so it cannot be sent.")
    if order["execution_status"] == "uncertain":
        raise HTTPException(
            409, "The earlier attempt timed out and may have been delivered. "
                 "Check the supplier before retrying."
        )
    result = execute_po(po_id)
    return {"po_id": po_id, "execution_status": result["status"],
            "message": result["message"]}