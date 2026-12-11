import requests
import streamlit as st

API = "http://localhost:8000"
ROLES = ["manager", "finance_manager", "director"]

st.set_page_config(page_title="Procurement Agent", layout="wide")
st.title("Procurement Agent")
st.caption("Employees submit requests. The agent prepares a purchase order. "
           "A manager approves or rejects it.")

tab_emp, tab_mgr = st.tabs(["Employee: new request", "Manager: approvals"])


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