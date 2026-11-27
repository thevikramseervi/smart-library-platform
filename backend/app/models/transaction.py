"""Transaction database model."""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, Integer, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.book_copy import BookCopy
    from app.models.fine import Fine
    from app.models.user import User


class TransactionStatus(str, enum.Enum):
    """Circulation transaction lifecycle status."""

    ISSUED = "ISSUED"
    RETURNED = "RETURNED"
    LOST = "LOST"


class Transaction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Book copy issue/return record."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("renewal_count >= 0", name="ck_transactions_renewal_count_nonnegative"),
        Index("ix_transactions_student_id_status", "student_id", "status"),
        Index("ix_transactions_status", "status"),
        Index("ix_transactions_due_at", "due_at"),
        Index(
            "uq_transactions_one_open_loan_per_copy",
            "book_copy_id",
            unique=True,
            postgresql_where=text("status = 'ISSUED'"),
        ),
    )

    book_copy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("book_copies.id"),
        nullable=False,
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )
    issued_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_at: Mapped[date] = mapped_column(Date, nullable=False)
    renewal_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lost_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    loss_reported_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[TransactionStatus] = mapped_column(
        Enum(TransactionStatus, name="transactionstatus", create_type=False),
        nullable=False,
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reservations.id"),
        nullable=True,
    )
    returned_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )

    book_copy: Mapped["BookCopy"] = relationship("BookCopy", back_populates="transactions")
    student: Mapped["User"] = relationship("User", foreign_keys=[student_id])
    issuer: Mapped["User"] = relationship("User", foreign_keys=[issued_by])
    fine: Mapped["Fine | None"] = relationship(
        "Fine",
        primaryjoin="and_(Transaction.id == Fine.transaction_id, Fine.kind == 'OVERDUE')",
        viewonly=True,
        uselist=False,
    )
