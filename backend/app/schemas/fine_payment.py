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
