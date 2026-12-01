"""Poll the durable email outbox and periodically generate loan reminders."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from threading import Event
from uuid import UUID

from app.core.clock import utc_now
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import setup_logging
from app.repositories.email_outbox_repository import EmailOutboxRepository
from app.services.email_delivery_service import EmailProviderError, send_email
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)
LEASE_DURATION = timedelta(minutes=2)
REMINDER_INTERVAL_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class ClaimedEmail:
    id: UUID
    dedupe_key: str
    recipient: str
    subject: str
    html_body: str
    text_body: str
    attempt_count: int


def _claim_one() -> ClaimedEmail | None:
    now = utc_now()
    with SessionLocal() as db:
        job = EmailOutboxRepository(db).claim_one(
            now=now,
            lease_until=now + LEASE_DURATION,
        )
        if job is None:
            return None
        return ClaimedEmail(
            id=job.id,
            dedupe_key=job.dedupe_key,
            recipient=job.recipient,
            subject=job.subject,
            html_body=job.html_body,
            text_body=job.text_body,
            attempt_count=job.attempt_count,
        )


def _finish_success(job: ClaimedEmail, provider_message_id: str) -> None:
    with SessionLocal() as db:
        row = EmailOutboxRepository(db).get(job.id)
        if row is None or row.status != "SENDING":
            return
        row.status = "SENT"
        row.sent_at = utc_now()
        row.locked_until = None
        row.provider_message_id = provider_message_id
        row.last_error = None
        db.commit()


def _finish_failure(job: ClaimedEmail, error: EmailProviderError) -> None:
    now = utc_now()
    with SessionLocal() as db:
        row = EmailOutboxRepository(db).get(job.id)
        if row is None or row.status != "SENDING":
            return
        terminal = not error.retryable or job.attempt_count >= settings.EMAIL_WORKER_MAX_ATTEMPTS
        row.status = "FAILED" if terminal else "PENDING"
        row.locked_until = None
        row.last_error = str(error)[:1000]
        if not terminal:
            delay_seconds = min(60 * (2 ** (job.attempt_count - 1)), 6 * 60 * 60)
            row.available_at = now + timedelta(seconds=delay_seconds)
        db.commit()
        if terminal:
            logger.error(
                "Email delivery stopped after %s attempts for job %s",
                job.attempt_count,
                job.id,
            )
        else:
            logger.warning("Email delivery will retry for job %s", job.id)


def process_one_email() -> bool:
    """Send one due email. Return whether a queued email was found."""
    job = _claim_one()
    if job is None:
        return False
    try:
        provider_message_id = send_email(
            dedupe_key=job.dedupe_key,
            recipient=job.recipient,
            subject=job.subject,
            html_body=job.html_body,
            text_body=job.text_body,
        )
    except EmailProviderError as error:
        _finish_failure(job, error)
    except Exception as error:  # noqa: BLE001 - one bad job must not stop the worker
        logger.exception("Unexpected email worker error for job %s", job.id)
        _finish_failure(job, EmailProviderError(str(error), retryable=True))
    else:
        _finish_success(job, provider_message_id)
        logger.info("Email delivered for job %s", job.id)
    return True


def create_due_reminders() -> int:
    """Create due-soon/overdue notices and their email outbox rows once per event."""
    with SessionLocal() as db:
        return NotificationService(db).create_due_reminders_for_all_students()


def run(stop_event: Event | None = None) -> None:
    """Poll the outbox until stopped by the process manager or app shutdown."""
    if settings.EMAIL_PROVIDER != "resend":
        raise RuntimeError("Set EMAIL_PROVIDER=resend before starting the email worker")
    setup_logging()
    logger.info("Email worker started")
    next_reminder_run = 0.0
    while stop_event is None or not stop_event.is_set():
        now = time.monotonic()
        if now >= next_reminder_run:
            try:
                created = create_due_reminders()
                logger.info("Scheduled loan reminder sweep processed %s active loans", created)
                next_reminder_run = time.monotonic() + REMINDER_INTERVAL_SECONDS
            except Exception:  # noqa: BLE001 - transient database errors should not end the worker
                logger.exception("Loan reminder sweep failed; it will retry later")
                next_reminder_run = time.monotonic() + 5 * 60

        try:
            processed = process_one_email()
        except Exception:  # noqa: BLE001 - keep polling after an unexpected job-level failure
            logger.exception("Email outbox poll failed")
            processed = False
        if not processed:
            wait_seconds = max(1, settings.EMAIL_WORKER_POLL_SECONDS)
            if stop_event is None:
                time.sleep(wait_seconds)
            else:
                stop_event.wait(wait_seconds)


if __name__ == "__main__":
    run()
