"""Fine schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class FinePaymentRequest(BaseModel):
    payment_method: Literal["CASH", "DESK"] = "DESK"


class ReceiptItem(BaseModel):
    book_title: str
    inventory_code: str
    reason: str
    amount: Decimal


class FineReceipt(BaseModel):
    student_name: str
    paid_at: datetime | None
    payment_method: str | None
    reference: str | None
    mode: Literal["test", "live"] | None = None
    total: Decimal
    items: list[ReceiptItem]


class FineResponse(BaseModel):
    """Fine details."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    transaction_id: UUID
    student_name: str
    student_code: str | None
    book_title: str
    inventory_code: str
    due_at: date
    amount: Decimal
    reason: str
    paid: bool
    paid_at: datetime | None
    payment_method: str | None = None
    created_at: datetime
    is_accruing: bool = False
    is_capped: bool = False
    payment_pending: bool = False


class StudentFineBalanceResponse(BaseModel):
    """Unpaid fine totals grouped by student."""

    student_id: UUID
    student_name: str
    student_code: str | None
    total_outstanding: Decimal
    accruing_amount: Decimal
    finalized_unpaid_amount: Decimal
    unpaid_fine_count: int
    accruing_fine_count: int
