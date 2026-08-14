"""API endpoints for submitting, listing, and reviewing expenses (see docs/ARCHITECTURE.md)."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.insights import generate_insight
from app.models import Expense
from app.schemas import ApproveRequest, ExpenseCreate, ExpenseOut, RejectRequest

router = APIRouter()

ExpenseStatus = Literal["PENDING", "APPROVED", "REJECTED"]


@router.post("/expenses", response_model=ExpenseOut, status_code=status.HTTP_201_CREATED)
def create_expense(payload: ExpenseCreate, db: Session = Depends(get_db)) -> Expense:
    """Submit a new expense in its original currency, stored with status PENDING."""
    fx_rate_scaled = 1_000_000
    # TODO: replace with a live rate from app/fx.py and compute
    # base_amount_minor = round(original_amount_minor * fx_rate_scaled / 1_000_000).
    base_amount_minor = payload.original_amount_minor

    expense = Expense(
        description=payload.description,
        category=payload.category,
        original_amount_minor=payload.original_amount_minor,
        original_currency=payload.original_currency,
        fx_rate_scaled=fx_rate_scaled,
        base_amount_minor=base_amount_minor,
        submitted_by=payload.submitted_by,
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)
    return expense


@router.get("/expenses", response_model=list[ExpenseOut])
def list_expenses(
    status: ExpenseStatus | None = Query(default=None),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[Expense]:
    """List expenses, optionally filtered by status and/or category."""
    stmt = select(Expense)
    if status is not None:
        stmt = stmt.where(Expense.status == status)
    if category is not None:
        stmt = stmt.where(Expense.category == category)
    return list(db.execute(stmt).scalars().all())


@router.get("/expenses/{expense_id}", response_model=ExpenseOut)
def get_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    """Fetch a single expense by id, or 404 if it doesn't exist."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Expense not found")
    return expense


@router.post("/expenses/{expense_id}/approve", response_model=ExpenseOut)
def approve_expense(expense_id: int, payload: ApproveRequest, db: Session = Depends(get_db)) -> Expense:
    """Approve a pending expense; 404 if missing, 409 if not currently PENDING."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Expense not found")

    stmt = (
        update(Expense)
        .where(Expense.id == expense_id, Expense.status == "PENDING")
        .values(status="APPROVED", reviewed_by=payload.reviewed_by, reviewed_at=datetime.utcnow())
    )
    result = db.execute(stmt)
    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Expense is not pending")

    db.commit()
    db.refresh(expense)
    return expense


@router.get("/reports/insights")
def get_insights(db: Session = Depends(get_db)) -> dict[str, str]:
    """Summarize all expenses and return AI-generated spending insights."""
    expenses = list(db.execute(select(Expense)).scalars().all())
    expense_dicts = [
        {
            "amount_base_minor": expense.base_amount_minor,
            "category": expense.category,
            "status": expense.status,
        }
        for expense in expenses
    ]
    insight = generate_insight(expense_dicts)
    return {"insight": insight}


@router.post("/expenses/{expense_id}/reject", response_model=ExpenseOut)
def reject_expense(expense_id: int, payload: RejectRequest, db: Session = Depends(get_db)) -> Expense:
    """Reject a pending expense; 404 if missing, 409 if not currently PENDING."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Expense not found")

    stmt = (
        update(Expense)
        .where(Expense.id == expense_id, Expense.status == "PENDING")
        .values(
            status="REJECTED",
            reviewed_by=payload.reviewed_by,
            reviewed_at=datetime.utcnow(),
            rejection_reason=payload.rejection_reason,
        )
    )
    result = db.execute(stmt)
    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Expense is not pending")

    db.commit()
    db.refresh(expense)
    return expense
