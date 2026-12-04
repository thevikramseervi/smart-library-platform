"""Student checkout API schemas."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class FineCheckoutRequest(BaseModel):
    """A group of unique charges selected by the student."""

    fine_ids: list[UUID] = Field(min_length=1)


class FineCheckoutResponse(BaseModel):
    id: UUID
    fine_ids: list[UUID]
    amount_paise: int
    status: Literal["pending", "paid", "cancelled", "expired"]
    checkout_url: str | None
    expires_at: datetime


class FineCheckoutState(BaseModel):
    mode: Literal["off", "test", "live"]
    checkout: FineCheckoutResponse | None = None
    blocked_by_pending_checkout: bool = False


class StaffFinePayment(BaseModel):
    id: UUID
    student_name: str
    student_code: str | None
    student_email: str
    amount_paise: int
    mode: Literal["test", "live"]
    status: Literal["pending", "paid", "cancelled", "expired"]
    provider_link_id: str
    provider_payment_id: str | None
    created_at: datetime
    paid_at: datetime | None
    can_recheck: bool
    needs_attention: bool


class StaffPaymentSummary(BaseModel):
    pending: int
    needs_attention: int
    paid_today: int


class StaffPaymentItem(BaseModel):
    fine_id: UUID
    book_title: str
    inventory_code: str
    reason: str
    amount_paise: int
    fine_paid: bool


class StaffPaymentDetails(StaffFinePayment):
    expires_at: datetime
    items: list[StaffPaymentItem]
