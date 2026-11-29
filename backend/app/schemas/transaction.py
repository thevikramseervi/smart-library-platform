"""Circulation transaction schemas."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TransactionIssueRequest(BaseModel):
    """Payload for issuing a book copy to a student."""

    book_copy_id: UUID | None = None
    student_id: UUID | None = None
    inventory_code: str | None = Field(default=None, max_length=100)
    student_code: str | None = Field(default=None, max_length=100)
    bypass_reservation: bool = False

    @model_validator(mode="after")
    def validate_identifier_pairs(self) -> "TransactionIssueRequest":
        """Require either UUID pair or code pair."""
        has_uuid_pair = self.book_copy_id is not None and self.student_id is not None
        has_code_pair = self.inventory_code is not None and self.student_code is not None
        if has_uuid_pair == has_code_pair:
            raise ValueError(
                "Provide either book_copy_id and student_id, or inventory_code and student_code",
            )
        return self


class TransactionReturnRequest(BaseModel):
    """Payload for returning a borrowed book copy."""

    book_copy_id: UUID | None = None
    inventory_code: str | None = Field(default=None, max_length=100)
    pay_fine: bool = False
    payment_method: Literal["CASH", "DESK"] = "DESK"

    @model_validator(mode="after")
    def validate_identifier(self) -> "TransactionReturnRequest":
        """Require exactly one copy identifier."""
        if (self.book_copy_id is None) == (self.inventory_code is None):
            raise ValueError("Provide either book_copy_id or inventory_code")
        return self


class TransactionLossRequest(BaseModel):
    """Staff confirmation of a lost copy and its replacement charge."""

    reported_on: date
    replacement_charge: Decimal = Field(ge=0, max_digits=10, decimal_places=2)


class TransactionUserSummary(BaseModel):
    """Minimal user details on a transaction."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    first_name: str
    last_name: str
    email: str
    student_code: str | None


class TransactionBookSummary(BaseModel):
    """Minimal book details on a transaction."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str


class TransactionCopySummary(BaseModel):
    """Minimal book copy details on a transaction."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    inventory_code: str
    book_id: UUID
    book: TransactionBookSummary


class StudentTransactionCopySummary(BaseModel):
    """Book copy details safe to expose in the student's loan view."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    book_id: UUID
    book: TransactionBookSummary


class TransactionResponse(BaseModel):
    """Circulation transaction with computed overdue flag."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    book_copy_id: UUID
    student_id: UUID
    issued_by: UUID
    issued_at: datetime
    due_at: date
    renewal_count: int
    max_renewals: int
    returned_at: datetime | None
    lost_at: datetime | None = None
    loss_reported_on: date | None = None
    status: str
    is_overdue: bool
    fine_amount: Decimal | None = None
    fine_is_capped: bool | None = None
    reservation_id: UUID | None = None
    returned_by: UUID | None = None
    book_copy: TransactionCopySummary
    student: TransactionUserSummary
    issuer: TransactionUserSummary


class StudentActiveTransactionResponse(TransactionResponse):
    """Active-loan response that omits staff-only inventory identifiers."""

    book_copy: StudentTransactionCopySummary
