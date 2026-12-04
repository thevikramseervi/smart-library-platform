"""Recover pending fine payments independently of the student's browser."""

import logging
from threading import Event

from app.core.database import SessionLocal
from app.services.fine_payment_service import FinePaymentService

logger = logging.getLogger(__name__)
_BATCH_SIZE = 10
_ACTIVE_WAIT_SECONDS = 60
_IDLE_WAIT_SECONDS = 600


def reconcile_due_payments(stop_event: Event) -> int:
    """Make a bounded pass over due payments, committing one checkout at a time."""
    processed = 0
    for _ in range(_BATCH_SIZE):
        if stop_event.is_set():
            break
        with SessionLocal() as db:
            if not FinePaymentService(db).reconcile_next_due_payment():
                break
        processed += 1
    return processed


def run(stop_event: Event) -> None:
    """Run periodic passes until the API shuts down."""
    logger.info("Payment reconciliation worker started")
    while not stop_event.is_set():
        try:
            processed = reconcile_due_payments(stop_event)
        except Exception:  # noqa: BLE001 - a temporary failure must not stop reconciliation
            logger.exception("Payment reconciliation pass failed")
            stop_event.wait(_ACTIVE_WAIT_SECONDS)
        else:
            stop_event.wait(_ACTIVE_WAIT_SECONDS if processed else _IDLE_WAIT_SECONDS)
