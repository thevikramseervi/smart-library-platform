"""Fine repository."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, joinedload

from app.core.sql import contains_pattern
from app.models.book import Book
from app.models.book_copy import BookCopy
from app.models.fine import Fine
from app.models.fine_payment import FinePayment, FinePaymentItem
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.repositories.base import BaseRepository


class FineRepository(BaseRepository[Fine]):
    """Database access for fines."""

    def __init__(self, db: Session) -> None:
        super().__init__(Fine, db)

    @staticmethod
    def _with_relations():
        """Load the borrower and physical book copy for fine display."""
        return select(Fine).options(
            joinedload(Fine.transaction).joinedload(Transaction.student),
            joinedload(Fine.transaction)
            .joinedload(Transaction.book_copy)
            .joinedload(BookCopy.book),
        )

    def get_overdue_for_transaction(self, transaction_id: UUID) -> Fine | None:
        """Return the overdue charge for this loan."""
        statement = select(Fine).where(
            Fine.transaction_id == transaction_id, Fine.kind == "OVERDUE"
        )
        return self.db.execute(statement).scalar_one_or_none()

    def receipt_charges(self, payment_id: UUID) -> list[tuple[Fine, Decimal]]:
        """Load all receipt lines together with the amounts captured at checkout."""
        rows = self.db.execute(
            self._with_relations()
            .add_columns(FinePaymentItem.amount_paise)
            .join(FinePaymentItem, FinePaymentItem.fine_id == Fine.id)
            .where(FinePaymentItem.payment_id == payment_id)
            .order_by(Fine.id)
        )
        return [(fine, Decimal(amount_paise) / 100) for fine, amount_paise in rows]

    def lock_for_payment(self, fine_id: UUID) -> bool:
        """Serialize staff payment with online checkout for the same fine."""
        return (
            self.db.scalar(select(Fine.id).where(Fine.id == fine_id).with_for_update()) is not None
        )

    def pending_checkout_fine_ids(self, fine_ids: list[UUID]) -> set[UUID]:
        if not fine_ids:
            return set()
        return set(
            self.db.scalars(
                select(FinePaymentItem.fine_id)
                .join(FinePayment, FinePayment.id == FinePaymentItem.payment_id)
                .where(
                    FinePaymentItem.fine_id.in_(fine_ids),
                    FinePayment.status == "pending",
                )
            )
        )

    def mark_paid_if_unpaid(self, fine_id: UUID, payment_method: str = "DESK") -> int | None:
        """Atomically mark an unpaid fine paid.

        Returns the number of rows updated (0 when already paid), or None
        when the fine does not exist. The conditional UPDATE makes concurrent
        double-pay attempts deterministic instead of last-writer-wins.
        """
        exists = self.db.execute(select(Fine.id).where(Fine.id == fine_id)).scalar_one_or_none()
        if exists is None:
            return None
        statement = (
            update(Fine)
            .where(Fine.id == fine_id, Fine.paid.is_(False))
            .values(paid=True, paid_at=datetime.now(UTC), payment_method=payment_method)
        )
        result = self.db.execute(statement)
        return result.rowcount

    def has_unpaid_for_student(self, student_id: UUID) -> bool:
        """Return True if the student has any unpaid fine."""
        statement = (
            select(func.count())
            .select_from(Fine)
            .join(Transaction, Fine.transaction_id == Transaction.id)
            .where(
                Transaction.student_id == student_id,
                Fine.paid.is_(False),
                Fine.amount > Decimal("0"),
            )
        )
        return self.db.execute(statement).scalar_one() > 0

    def list_for_student(self, student_id: UUID) -> list[Fine]:
        """Return fines for a student."""
        statement = (
            self._with_relations()
            .join(Transaction, Fine.transaction_id == Transaction.id)
            .where(Transaction.student_id == student_id)
            .order_by(Fine.created_at.desc())
        )
        return list(self.db.execute(statement).scalars().all())

    def list_fines(
        self,
        *,
        page: int,
        page_size: int,
        paid: bool | None = None,
        student_id: UUID | None = None,
        q: str | None = None,
    ) -> tuple[list[Fine], int]:
        """Return paginated fines with optional filters."""
        statement = self._with_relations().join(Transaction, Fine.transaction_id == Transaction.id)
        if paid is not None:
            statement = statement.where(Fine.paid.is_(paid))
        if student_id is not None:
            statement = statement.where(Transaction.student_id == student_id)
        if q:
            pattern = contains_pattern(q)
            statement = (
                statement.join(BookCopy, Transaction.book_copy_id == BookCopy.id)
                .join(Book, BookCopy.book_id == Book.id)
                .join(User, Transaction.student_id == User.id)
                .where(
                    or_(
                        Book.title.ilike(pattern),
                        BookCopy.inventory_code.ilike(pattern),
                        User.first_name.ilike(pattern),
                        User.last_name.ilike(pattern),
                        User.student_code.ilike(pattern),
                        User.email.ilike(pattern),
                    )
                )
            )

        total = self.db.execute(select(func.count()).select_from(statement.subquery())).scalar_one()
        statement = (
            statement.order_by(Fine.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(self.db.execute(statement).scalars().all())
        return items, total

    def list_student_balances(
        self,
        *,
        page: int,
        page_size: int,
        q: str | None = None,
    ) -> tuple[list[dict], int]:
        """Return paginated unpaid fine totals grouped by student."""
        zero = literal(Decimal("0.00"))
        accruing_case = case(
            (Transaction.status == TransactionStatus.ISSUED, Fine.amount),
            else_=zero,
        )
        finalized_case = case(
            (Transaction.status != TransactionStatus.ISSUED, Fine.amount),
            else_=zero,
        )
        accruing_count_case = case(
            (Transaction.status == TransactionStatus.ISSUED, 1),
            else_=0,
        )
        statement = (
            select(
                User.id.label("student_id"),
                User.first_name,
                User.last_name,
                User.student_code,
                func.sum(Fine.amount).label("total_outstanding"),
                func.sum(accruing_case).label("accruing_amount"),
                func.sum(finalized_case).label("finalized_unpaid_amount"),
                func.count(Fine.id).label("unpaid_fine_count"),
                func.sum(accruing_count_case).label("accruing_fine_count"),
            )
            .join(Transaction, Fine.transaction_id == Transaction.id)
            .join(User, Transaction.student_id == User.id)
            .where(Fine.paid.is_(False), Fine.amount > 0)
        )
        if q:
            pattern = contains_pattern(q)
            statement = statement.where(
                or_(
                    User.first_name.ilike(pattern),
                    User.last_name.ilike(pattern),
                    func.concat(User.first_name, " ", User.last_name).ilike(pattern),
                    User.student_code.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )

        statement = statement.group_by(User.id).having(func.sum(Fine.amount) > 0)
        total = self.db.execute(
            select(func.count()).select_from(statement.order_by(None).subquery())
        ).scalar_one()
        rows = (
            self.db.execute(
                statement.order_by(func.sum(Fine.amount).desc(), User.last_name, User.first_name)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .mappings()
            .all()
        )
        items = [
            {
                "student_id": row["student_id"],
                "student_name": f"{row['first_name']} {row['last_name']}".strip(),
                "student_code": row["student_code"],
                "total_outstanding": row["total_outstanding"],
                "accruing_amount": row["accruing_amount"],
                "finalized_unpaid_amount": row["finalized_unpaid_amount"],
                "unpaid_fine_count": row["unpaid_fine_count"],
                "accruing_fine_count": row["accruing_fine_count"],
            }
            for row in rows
        ]
        return items, total

    def get_by_id(self, fine_id: UUID) -> Fine | None:
        """Fetch a fine by id."""
        statement = self._with_relations().where(Fine.id == fine_id)
        return self.db.execute(statement).scalar_one_or_none()

    def create(self, fine: Fine) -> Fine:
        """Persist a new fine."""
        self.db.add(fine)
        self.db.flush()
        return fine

    def save_accrued_many(self, accrued: list[tuple[UUID, Decimal, int]]) -> None:
        """Create or refresh overdue balances with one batched statement."""
        if not accrued:
            return

        statement = pg_insert(Fine).values(
            [
                {
                    "transaction_id": transaction_id,
                    "kind": "OVERDUE",
                    "amount": amount,
                    "reason": f"Currently overdue: {days_late} day(s)",
                    "paid": False,
                }
                for transaction_id, amount, days_late in accrued
            ]
        )
        self.db.execute(
            statement.on_conflict_do_update(
                index_elements=[Fine.transaction_id, Fine.kind],
                set_={
                    "amount": statement.excluded.amount,
                    "reason": statement.excluded.reason,
                    "updated_at": func.now(),
                },
                # A paid fine must never become unpaid due to a concurrent refresh.
                where=Fine.paid.is_(False)
                & (
                    (Fine.amount != statement.excluded.amount)
                    | (Fine.reason != statement.excluded.reason)
                ),
            )
        )
