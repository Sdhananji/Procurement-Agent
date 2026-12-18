import requests
import streamlit as st

API = "http://localhost:8000"
ROLES = ["manager", "finance_manager", "director"]

st.set_page_config(page_title="Procurement Agent", layout="wide")
st.title("Procurement Agent")
st.caption("Employees submit requests. The agent prepares a purchase order. "
           "A manager approves or rejects it.")

tab_emp, tab_mgr, tab_quote = st.tabs(["Employee: new request", "Manager: approvals", "Buyer: quotations"])


def call_api(method: str, path: str, **kwargs):
    try:
        r = requests.request(method, f"{API}{path}", timeout=1800, **kwargs)
    except requests.ConnectionError:
        st.error("Cannot reach the API. Is uvicorn running on port 8000?")
        return None
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", r.text)
        except ValueError:
            detail = r.text
        st.error(f"{r.status_code}: {detail}")
        return None
    return r.json()


with tab_emp:
    text = st.text_area(
        "What do you need?",
        placeholder="500 pairs of Men's Black School Shoes for Colombo",
        height=100,
    )
    if st.button("Submit request", type="primary"):
        if not text.strip():
            st.warning("Please type a request first.")
        else:
            with st.spinner("The agent is checking stock, comparing suppliers "
                            "and checking policy..."):
                data = call_api("POST", "/requests", json={"request_text": text})
            if data:
                status = data["status"]
                if status == "pending_approval":
                    st.success(f"Purchase order #{data['po_id']} drafted and sent for "
                               f"approval ({data['required_approval'].replace('_', ' ')}).")
                    st.write(data["message"])
                elif status == "needs_human_review":
                    st.warning(data["message"])
                else:
                    st.info(data["message"])

with tab_mgr:
    if "flash" in st.session_state:
        st.success(st.session_state.pop("flash"))

    st.button("Refresh list")
    items = call_api("GET", "/approvals") or []
    if not items:
        st.info("No purchase orders are waiting for approval.")

    for item in items:
        with st.container(border=True):
            st.subheader(f"PO #{item['po_id']}: {item['quantity']} x "
                         f"{item['product']} for {item['branch']}")
            c1, c2, c3 = st.columns(3)
            c1.metric("Supplier", item["supplier"])
            c2.metric("Total", f"Rs {item['total_cost']:,.2f}")
            c3.metric("Approval needed",
                      item["required_approval_level"].replace("_", " ").title())
            st.write(item["recommendation"])
            for w in item["warnings"]:
                st.warning(w)
            st.caption("Policy clauses: " + ", ".join(item["cited_clauses"]))

            with st.form(f"decision_{item['po_id']}"):
                role = st.selectbox("Your role", ROLES)
                name = st.text_input("Your name")
                comment = st.text_area("Comment (required if rejecting)")
                col_a, col_r = st.columns(2)
                approve = col_a.form_submit_button("Approve", type="primary")
                reject = col_r.form_submit_button("Reject")

            if approve or reject:
                if not name.strip():
                    st.warning("Please enter your name.")
                else:
                    result = call_api(
                        "POST", f"/approvals/{item['po_id']}/decision",
                        json={"approved": bool(approve), "role": role,
                              "approver": name.strip(),
                              "comment": comment.strip() or None},
                    )
                    if result:
                        st.session_state["flash"] = result["message"]
                        st.rerun()

with tab_quote:
    st.caption("Upload a supplier quotation (PDF). The agent reads it, and you review "
               "the details before anything is saved.")
    suppliers = call_api("GET", "/suppliers") or []
    products = call_api("GET", "/products") or []
    sup_names = {s["id"]: s["name"] for s in suppliers}
    prod_names = {p["id"]: f"{p['name']} ({p['sku']})" for p in products}

    uploaded = st.file_uploader("Quotation PDF", type=["pdf"])
    if uploaded and st.button("Extract details"):
        with st.spinner("Reading the document..."):
            st.session_state["quote"] = call_api(
                "POST", "/quotations/extract",
                files={"file": (uploaded.name, uploaded.getvalue(), "application/pdf")},
            )

    q = st.session_state.get("quote")
    if q:
        for e in q["errors"]:
            st.error(e)
        for w in q["warnings"]:
            st.warning(w)
        ex = q["extracted"]
        sup_ids, prod_ids = list(sup_names), list(prod_names)

        with st.form("save_quotation"):
            supplier_id = st.selectbox(
                "Supplier", sup_ids, format_func=sup_names.get,
                index=sup_ids.index(q["supplier_id"]) if q["supplier_id"] in sup_ids else None)
            product_id = st.selectbox(
                "Product", prod_ids, format_func=prod_names.get,
                index=prod_ids.index(q["product_id"]) if q["product_id"] in prod_ids else None)
            price = st.number_input("Unit price (Rs)", min_value=0.0, step=10.0,
                                    value=float(ex["unit_price"] or 0.0))
            days = st.number_input("Delivery days", min_value=1, step=1,
                                   value=int(ex["delivery_days"] or 1))
            moq = st.number_input("Minimum order quantity", min_value=1, step=1,
                                  value=int(ex["min_order_qty"] or 1))
            valid_until = st.text_input("Valid until (YYYY-MM-DD)",
                                        value=ex["valid_until"] or "")
            reviewer = st.text_input("Your name")
            save = st.form_submit_button("Save quotation", type="primary")

        if save:
            if supplier_id is None or product_id is None:
                st.warning("Please choose the supplier and the product.")
            elif not reviewer.strip():
                st.warning("Please enter your name.")
            else:
                result = call_api("POST", "/quotations", json={
                    "supplier_id": supplier_id, "product_id": product_id,
                    "unit_price": price, "delivery_days": int(days),
                    "min_order_qty": int(moq),
                    "valid_until": valid_until.strip() or None,
                    "source_file": q["file_name"], "confirmed_by": reviewer.strip(),
                })
                if result:
                    st.success(f"Quotation #{result['quotation_id']} saved. "
                               "It will be used for the next purchase request.")
                    st.session_state.pop("quote", None)