"""A checkout and the charges assigned to it."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class FinePayment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Snapshot of a single hosted checkout for one or more fines."""

    __tablename__ = "fine_payments"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_fine_payments_amount"),
        CheckConstraint("mode IN ('test', 'live')", name="ck_fine_payments_mode"),
        CheckConstraint(
            "status IN ('pending', 'paid', 'cancelled', 'expired')",
            name="ck_fine_payments_status",
        ),
        Index(
            "uq_fine_payments_pending_student",
            "student_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_fine_payments_student_created", "student_id", "created_at"),
        Index(
            "ix_fine_payments_due_recheck", "mode", "next_recheck_at", "id",
            postgresql_where=text("status = 'pending' AND next_recheck_at IS NOT NULL"),
        ),
    )

    student_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    mode: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(12))
    provider_link_id: Mapped[str] = mapped_column(String(64), unique=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    checkout_url: Mapped[str] = mapped_column(String(512))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_recheck_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '2 minutes'")
    )


class FinePaymentItem(Base):
    """A fine and the full amount included in this checkout."""

    __tablename__ = "fine_payment_items"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_fine_payment_items_amount"),
        Index("ix_fine_payment_items_fine_id", "fine_id"),
    )

    payment_id: Mapped[UUID] = mapped_column(
        ForeignKey("fine_payments.id", ondelete="CASCADE"), primary_key=True
    )
    fine_id: Mapped[UUID] = mapped_column(ForeignKey("fines.id"), primary_key=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
