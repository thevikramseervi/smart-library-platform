"""Transaction repository."""

from datetime import date
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.clock import utc_today
from app.core.sql import contains_pattern
from app.models.book import Book
from app.models.book_copy import BookCopy
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.repositories.base import BaseRepository


class TransactionRepository(BaseRepository[Transaction]):
    """Database access for circulation transactions."""

    def __init__(self, db: Session) -> None:
        super().__init__(Transaction, db)

    def _with_relations(self):
        """Base select with eager-loaded relations."""
        return select(Transaction).options(
            joinedload(Transaction.book_copy).joinedload(BookCopy.book),
            joinedload(Transaction.student),
            joinedload(Transaction.issuer),
            joinedload(Transaction.fine),
        )

    def get_by_id_with_relations(self, transaction_id: UUID) -> Transaction | None:
        """Fetch a transaction with related entities."""
        statement = self._with_relations().where(Transaction.id == transaction_id)
        return self.db.execute(statement).unique().scalar_one_or_none()

    def get_for_student_for_update(
        self,
        transaction_id: UUID,
        student_id: UUID,
    ) -> Transaction | None:
        """Fetch a student's loan with a row lock, hiding loans owned by others."""
        statement = (
            self._with_relations()
            .where(Transaction.id == transaction_id, Transaction.student_id == student_id)
            .with_for_update(of=Transaction)
        )
        return self.db.execute(statement).unique().scalar_one_or_none()

    def get_open_for_copy(self, book_copy_id: UUID) -> Transaction | None:
        """Return the open loan for a copy, if any."""
        statement = select(Transaction).where(
            Transaction.book_copy_id == book_copy_id,
            Transaction.status == TransactionStatus.ISSUED,
        )
        return self.db.execute(statement).scalar_one_or_none()

    def get_open_for_copy_for_update(self, book_copy_id: UUID) -> Transaction | None:
        """Lock and return the open loan for a copy."""
        statement = (
            select(Transaction)
            .where(
                Transaction.book_copy_id == book_copy_id,
                Transaction.status == TransactionStatus.ISSUED,
            )
            .with_for_update()
        )
        return self.db.execute(statement).scalar_one_or_none()

    def has_open_loan_for_book(self, student_id: UUID, book_id: UUID) -> bool:
        """Return True if the student has an open loan on any copy of the book."""
        statement = (
            select(func.count())
            .select_from(Transaction)
            .join(BookCopy, Transaction.book_copy_id == BookCopy.id)
            .where(
                Transaction.student_id == student_id,
                Transaction.status == TransactionStatus.ISSUED,
                BookCopy.book_id == book_id,
            )
        )
        return self.db.execute(statement).scalar_one() > 0

    def list_transactions(
        self,
        *,
        page: int,
        page_size: int,
        student_id: UUID | None = None,
        status: TransactionStatus | None = None,
        overdue: bool | None = None,
        closed: bool = False,
        book_id: UUID | None = None,
        q: str | None = None,
    ) -> tuple[list[Transaction], int]:
        """Return paginated transactions with optional filters."""
        statement = self._with_relations()

        if student_id is not None:
            statement = statement.where(Transaction.student_id == student_id)
        if status is not None:
            statement = statement.where(Transaction.status == status)
        if closed:
            statement = statement.where(Transaction.status != TransactionStatus.ISSUED)
        if overdue:
            statement = statement.where(
                Transaction.status == TransactionStatus.ISSUED,
                Transaction.due_at < utc_today(),
            )
        if book_id is not None:
            statement = statement.where(Transaction.book_copy.has(BookCopy.book_id == book_id))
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

        count_stmt = select(func.count()).select_from(statement.subquery())
        total = self.db.execute(count_stmt).scalar_one()

        statement = (
            statement.order_by(Transaction.issued_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(self.db.execute(statement).unique().scalars().all())
        return items, total

    def list_active_for_student(self, student_id: UUID) -> list[Transaction]:
        """Return open loans for a student ordered by due date."""
        statement = (
            self._with_relations()
            .where(
                Transaction.student_id == student_id,
                Transaction.status == TransactionStatus.ISSUED,
            )
            .order_by(Transaction.due_at.asc())
        )
        return list(self.db.execute(statement).unique().scalars().all())

    def list_open_overdue(self, student_id: UUID | None = None) -> list[tuple[UUID, date]]:
        """Return only loan IDs and due dates for overdue open loans."""
        statement = select(Transaction.id, Transaction.due_at).where(
            Transaction.status == TransactionStatus.ISSUED,
            Transaction.due_at < utc_today(),
        )
        if student_id is not None:
            statement = statement.where(Transaction.student_id == student_id)
        # Serialize accrual with loan closure so a stale refresh cannot overwrite a final fine.
        statement = statement.order_by(Transaction.id).with_for_update()
        return list(self.db.execute(statement).all())

    def count_active_for_student(self, student_id: UUID) -> int:
        """Count a student's open loans."""
        statement = (
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.student_id == student_id,
                Transaction.status == TransactionStatus.ISSUED,
            )
        )
        return self.db.execute(statement).scalar_one()

    def create(self, transaction: Transaction) -> Transaction:
        """Persist a new transaction."""
        self.db.add(transaction)
        self.db.flush()
        return transaction
