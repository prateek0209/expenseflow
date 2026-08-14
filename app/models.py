"""SQLAlchemy ORM model for the expenses table (see docs/ARCHITECTURE.md)."""

from datetime import datetime

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Expense(Base):
    """An expense submitted for approval, converted to base currency (INR) on write."""

    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("original_amount_minor > 0", name="ck_expenses_original_amount_minor_positive"),
        CheckConstraint("fx_rate_scaled > 0", name="ck_expenses_fx_rate_scaled_positive"),
        CheckConstraint("base_amount_minor > 0", name="ck_expenses_base_amount_minor_positive"),
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_expenses_status_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    description: Mapped[str] = mapped_column(nullable=False)
    category: Mapped[str] = mapped_column(nullable=False)

    # Amount as entered, in minor units (paise) of original_currency.
    original_amount_minor: Mapped[int] = mapped_column(nullable=False)
    original_currency: Mapped[str] = mapped_column(nullable=False)

    # FX rate applied at submission time, fixed-point scaled by 1_000_000.
    fx_rate_scaled: Mapped[int] = mapped_column(nullable=False)

    # original_amount_minor converted to INR minor units (paise) at submission time.
    base_amount_minor: Mapped[int] = mapped_column(nullable=False)

    # One of "PENDING", "APPROVED", "REJECTED" — enforced by ck_expenses_status_valid.
    status: Mapped[str] = mapped_column(nullable=False, default="PENDING")

    submitted_by: Mapped[str] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=datetime.utcnow)

    reviewed_by: Mapped[str | None] = mapped_column(default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(default=None)
    rejection_reason: Mapped[str | None] = mapped_column(default=None)
