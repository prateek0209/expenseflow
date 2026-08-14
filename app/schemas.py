"""Pydantic v2 request/response models for the expenses API (see docs/ARCHITECTURE.md)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExpenseCreate(BaseModel):
    """Request body for submitting a new expense, in the original currency."""

    description: str
    original_amount_minor: int = Field(gt=0)
    original_currency: str = Field(min_length=3, max_length=3)
    category: str
    submitted_by: str

    @field_validator("original_currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        """Normalise to uppercase and require a 3-letter alphabetic ISO-4217 code."""
        value = value.upper()
        if not value.isalpha():
            raise ValueError("original_currency must be a 3-letter alphabetic code")
        return value


class ApproveRequest(BaseModel):
    """Request body for approving a pending expense."""

    reviewed_by: str


class RejectRequest(BaseModel):
    """Request body for rejecting a pending expense."""

    reviewed_by: str
    rejection_reason: str | None = None


class ExpenseOut(BaseModel):
    """Response body for an expense record, including server-computed fields."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    category: str
    original_amount_minor: int
    original_currency: str
    fx_rate_scaled: int
    base_amount_minor: int
    status: str
    submitted_by: str
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    rejection_reason: str | None
