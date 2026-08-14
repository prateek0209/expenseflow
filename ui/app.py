"""Streamlit UI for the ExpenseFlow API: submit expenses, list them, and generate spending insights."""

import os

import httpx
import streamlit as st

API_BASE = os.environ.get("API_BASE", "http://127.0.0.1:8003")

STATUS_LABELS = {
    "PENDING": "🟡 Pending",
    "APPROVED": "🟢 Approved",
    "REJECTED": "🔴 Rejected",
}


def _get(path: str) -> httpx.Response | None:
    """GET a path from the API, showing a friendly error and returning None on connection failure."""
    try:
        return httpx.get(f"{API_BASE}{path}", timeout=10)
    except httpx.RequestError:
        st.error(f"Could not reach the ExpenseFlow API at {API_BASE}. Is the server running?")
        return None


def _post(path: str, json: dict) -> httpx.Response | None:
    """POST JSON to a path on the API, showing a friendly error and returning None on connection failure."""
    try:
        return httpx.post(f"{API_BASE}{path}", json=json, timeout=10)
    except httpx.RequestError:
        st.error(f"Could not reach the ExpenseFlow API at {API_BASE}. Is the server running?")
        return None


def _format_minor(amount_minor: int) -> str:
    """Format an integer minor-unit amount (e.g. paise) as a two-decimal major-unit string."""
    return f"{amount_minor / 100:.2f}"


st.title("ExpenseFlow")
st.caption("Submit expenses, review the queue, and generate AI spending insights.")

if "submitting" not in st.session_state:
    st.session_state.submitting = False
if "submit_result" not in st.session_state:
    st.session_state.submit_result = None
if "review_result" not in st.session_state:
    st.session_state.review_result = None

st.header("Submit an expense")

if st.session_state.submit_result is not None:
    level, message = st.session_state.submit_result
    if level == "success":
        st.success(message)
    else:
        st.error(message)
    st.session_state.submit_result = None

with st.form("submit_expense"):
    st.text_input("Description", key="expense_description")
    st.number_input("Amount", min_value=1, step=1, key="expense_amount")
    st.text_input("Currency", value="INR", max_chars=3, key="expense_currency")
    st.text_input("Category", key="expense_category")
    st.text_input("Submitted by", key="expense_submitted_by")
    submit_clicked = st.form_submit_button("Submit expense", disabled=st.session_state.submitting)

if submit_clicked and not st.session_state.submitting:
    st.session_state.submitting = True
    st.rerun()

if st.session_state.submitting:
    response = _post(
        "/expenses",
        {
            "description": st.session_state.expense_description,
            "original_amount_minor": int(st.session_state.expense_amount),
            "original_currency": st.session_state.expense_currency,
            "category": st.session_state.expense_category,
            "submitted_by": st.session_state.expense_submitted_by,
        },
    )
    if response is not None:
        if response.status_code == 201:
            st.session_state.submit_result = ("success", "Expense submitted.")
        else:
            st.session_state.submit_result = ("error", f"Submission failed: {response.text}")
    st.session_state.submitting = False
    st.rerun()

st.header("Expenses")
expenses = []
expenses_response = _get("/expenses")
if expenses_response is not None:
    if expenses_response.status_code == 200:
        expenses = expenses_response.json()
        table_rows = [
            {
                "ID": expense["id"],
                "Description": expense["description"],
                "Category": expense["category"],
                "Original Amount": f"{_format_minor(expense['original_amount_minor'])} {expense['original_currency']}",
                "Base Amount (INR)": f"₹{_format_minor(expense['base_amount_minor'])}",
                "Status": STATUS_LABELS.get(expense["status"], expense["status"]),
                "Submitted By": expense["submitted_by"],
            }
            for expense in expenses
        ]
        st.dataframe(table_rows, use_container_width=True)
    else:
        st.error(f"Could not load expenses: {expenses_response.text}")

st.header("Approve or reject an expense")

if st.session_state.review_result is not None:
    level, message = st.session_state.review_result
    if level == "success":
        st.success(message)
    else:
        st.error(message)
    st.session_state.review_result = None

pending_expenses = {expense["id"]: expense for expense in expenses if expense["status"] == "PENDING"}

if not pending_expenses:
    st.info("No pending expenses to review.")
else:
    reviewed_by = st.text_input("Reviewed by", key="review_reviewed_by")
    rejection_reason = st.text_input("Rejection reason (optional, used only on reject)", key="review_rejection_reason")
    selected_id = st.selectbox(
        "Expense",
        options=list(pending_expenses.keys()),
        format_func=lambda expense_id: (
            f"#{expense_id} — {pending_expenses[expense_id]['description']} "
            f"({pending_expenses[expense_id]['original_currency']} "
            f"{_format_minor(pending_expenses[expense_id]['original_amount_minor'])})"
        ),
        key="review_expense_id",
    )
    approve_col, reject_col = st.columns(2)
    approve_clicked = approve_col.button("Approve", use_container_width=True)
    reject_clicked = reject_col.button("Reject", use_container_width=True)

    if approve_clicked:
        response = _post(f"/expenses/{selected_id}/approve", {"reviewed_by": reviewed_by})
        if response is not None:
            if response.status_code == 200:
                st.session_state.review_result = ("success", f"Expense #{selected_id} approved.")
            else:
                st.session_state.review_result = ("error", f"Approval failed: {response.text}")
        st.rerun()

    if reject_clicked:
        payload = {"reviewed_by": reviewed_by, "rejection_reason": rejection_reason or None}
        response = _post(f"/expenses/{selected_id}/reject", payload)
        if response is not None:
            if response.status_code == 200:
                st.session_state.review_result = ("success", f"Expense #{selected_id} rejected.")
            else:
                st.session_state.review_result = ("error", f"Rejection failed: {response.text}")
        st.rerun()

st.header("Insights")
if st.button("Generate insights"):
    insights_response = _get("/reports/insights")
    if insights_response is not None:
        if insights_response.status_code == 200:
            st.markdown(insights_response.json()["insight"])
        else:
            st.error(f"Could not generate insights: {insights_response.text}")
