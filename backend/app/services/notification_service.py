"""Notification generation and user-scoped read operations."""

from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utc_today
from app.core.config import settings
from app.models.book import Book
from app.models.book_copy import BookCopy
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.repositories.notification_repository import NotificationRepository
from app.schemas.notification import NotificationCenterResponse, NotificationResponse
from app.services.email_delivery_service import queue_notification_email


class NotificationService:
    """Create circulation notifications and expose a user's notification center."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = NotificationRepository(db)

    def create_once(
        self,
        *,
        user_id: UUID,
        event_key: str,
        notification_type: str,
        title: str,
        message: str,
        link: str | None,
        user: User | None = None,
    ) -> None:
        """Add an idempotent notification to the caller's transaction."""
        self.repository.create_once(
            user_id=user_id,
            event_key=event_key,
            notification_type=notification_type,
            title=title,
            message=message,
            link=link,
        )
        if settings.EMAIL_PROVIDER != "off":
            queue_notification_email(
                self.db,
                user=user or self.db.get(User, user_id),
                user_id=user_id,
                event_key=event_key,
                notification_type=notification_type,
                title=title,
                message=message,
                link=link,
            )

    def create_due_reminders_for_all_students(self) -> int:
        """Persist due/overdue reminders on a schedule, not only when users open the app."""
        today = utc_today()
        last_reminder_day = today + timedelta(days=3)
        statement = (
            select(Transaction.id, Transaction.student_id, Transaction.due_at, Book.title, User)
            .join(BookCopy, Transaction.book_copy_id == BookCopy.id)
            .join(Book, BookCopy.book_id == Book.id)
            .join(User, Transaction.student_id == User.id)
            .where(
                Transaction.status == TransactionStatus.ISSUED,
                Transaction.due_at <= last_reminder_day,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        count = 0
        for transaction_id, student_id, due_at, book_title, student in self.db.execute(statement):
            overdue = due_at < today
            self.create_once(
                user_id=student_id,
                event_key=(
                    f"loan-overdue:{transaction_id}:{due_at.isoformat()}"
                    if overdue
                    else f"loan-due:{transaction_id}:{due_at.isoformat()}"
                ),
                notification_type="LOAN_OVERDUE" if overdue else "DUE_SOON",
                title="Book overdue" if overdue else "Book due soon",
                message=(
                    f"{book_title} is past its due date. Return it soon; "
                    "check My Loans for the current overdue days and fine balance."
                    if overdue
                    else f"{book_title} is due on {due_at.strftime('%d %b %Y')}."
                ),
                link="/circulation/my-loans",
                user=student,
            )
            count += 1
        self.db.commit()
        return count

    def mark_due_reminders_read(self, user_id: UUID, transaction_id: UUID) -> None:
        """Retire a due reminder when the loan's due date is extended."""
        self.repository.mark_due_reminders_read(user_id, transaction_id)

    def _create_loan_reminders(self, user: User) -> None:
        if user.role.name.upper() != "STUDENT":
            return

        today = utc_today()
        last_reminder_day = today + timedelta(days=3)
        statement = (
            select(Transaction.id, Transaction.due_at, Book.title)
            .join(BookCopy, Transaction.book_copy_id == BookCopy.id)
            .join(Book, BookCopy.book_id == Book.id)
            .where(
                Transaction.student_id == user.id,
                Transaction.status == TransactionStatus.ISSUED,
                Transaction.due_at <= last_reminder_day,
            )
        )
        reminders = []
        for transaction_id, due_at, book_title in self.db.execute(statement).all():
            if due_at < today:
                reminders.append({
                    "user_id": user.id,
                    "event_key": f"loan-overdue:{transaction_id}:{due_at.isoformat()}",
                    "notification_type": "LOAN_OVERDUE",
                    "title": "Book overdue",
                    "message": (
                        f"{book_title} is past its due date. Return it soon; "
                        "check My Loans for the current overdue days and fine balance."
                    ),
                    "link": "/circulation/my-loans",
                })
                continue

            reminders.append({
                "user_id": user.id,
                "event_key": f"loan-due:{transaction_id}:{due_at.isoformat()}",
                "notification_type": "DUE_SOON",
                "title": "Book due soon",
                "message": (
                    f"{book_title} is due on "
                    f"{due_at.strftime('%d %b %Y')}."
                ),
                "link": "/circulation/my-loans",
            })
        self.repository.create_many_once(reminders)

    def list_for_user(self, user: User) -> NotificationCenterResponse:
        """Generate due and overdue loan reminders and return recent notifications."""
        self._create_loan_reminders(user)
        self.db.commit()
        items = self.repository.list_for_user(user.id)
        return NotificationCenterResponse(
            items=[NotificationResponse.model_validate(item) for item in items],
            unread_count=self.repository.count_unread(user.id),
        )

    def mark_read(self, notification_id: UUID, user_id: UUID) -> NotificationResponse:
        """Mark one of the current user's notifications as read."""
        notification = self.repository.get_for_user(notification_id, user_id)
        if notification is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Notification not found",
            )
        self.repository.mark_read(notification_id, user_id)
        self.db.commit()
        refreshed = self.repository.get_for_user(notification_id, user_id)
        assert refreshed is not None
        return NotificationResponse.model_validate(refreshed)

    def mark_all_read(self, user_id: UUID) -> None:
        """Mark the current user's notifications as read."""
        self.repository.mark_all_read(user_id)
        self.db.commit()
