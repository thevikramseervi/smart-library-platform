"""Fine database model."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.transaction import Transaction


class Fine(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Charge linked to a circulation transaction."""

    __tablename__ = "fines"
    __table_args__ = (
        Index("ix_fines_paid", "paid"),
        UniqueConstraint("transaction_id", "kind", name="uq_fines_transaction_kind"),
        CheckConstraint("kind IN ('OVERDUE', 'REPLACEMENT')", name="ck_fines_kind"),
        CheckConstraint(
            "payment_method IS NULL OR (paid AND payment_method IN "
            "('ONLINE', 'DESK', 'CASH', 'UPI', 'CARD', 'NETBANKING'))",
            name="ck_fines_payment_method",
        ),
    )

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="OVERDUE")
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    paid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_method: Mapped[str | None] = mapped_column(String(16), nullable=True)

    transaction: Mapped["Transaction"] = relationship("Transaction")
