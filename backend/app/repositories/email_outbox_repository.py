"""Database operations for queued email delivery."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.email_outbox import EmailOutbox


class EmailOutboxRepository:
    """Persist and lease email jobs without holding locks during network calls."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def enqueue_once(
        self,
        *,
        dedupe_key: str,
        recipient: str,
        subject: str,
        html_body: str,
        text_body: str,
        event_type: str,
    ) -> None:
        statement = (
            insert(EmailOutbox)
            .values(
                dedupe_key=dedupe_key,
                recipient=recipient,
                subject=subject,
                html_body=html_body,
                text_body=text_body,
                metadata_json={"event_type": event_type},
            )
            .on_conflict_do_nothing(constraint="uq_email_outbox_dedupe_key")
        )
        self.db.execute(statement)

    def claim_one(self, *, now: datetime, lease_until: datetime) -> EmailOutbox | None:
        statement = (
            select(EmailOutbox)
            .where(
                or_(
                    (EmailOutbox.status == "PENDING") & (EmailOutbox.available_at <= now),
                    (EmailOutbox.status == "SENDING") & (EmailOutbox.locked_until <= now),
                )
            )
            .order_by(EmailOutbox.available_at, EmailOutbox.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = self.db.execute(statement).scalar_one_or_none()
        if job is None:
            return None
        job.status = "SENDING"
        job.locked_until = lease_until
        job.attempt_count += 1
        self.db.commit()
        self.db.refresh(job)
        return job

    def get(self, email_id: UUID) -> EmailOutbox | None:
        return self.db.get(EmailOutbox, email_id)
