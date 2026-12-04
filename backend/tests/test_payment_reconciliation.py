"""Background recovery for pending checkouts using an isolated Razorpay stub."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app import main
from app.core.clock import utc_now
from app.core.config import settings
from app.models.audit_log import AuditLog
from app.models.fine import Fine
from app.models.fine_payment import FinePayment, FinePaymentItem
from app.models.notification import Notification
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.workers import payment_reconciliation
from tests.db import TestingSessionLocal


@pytest.mark.parametrize("enabled,mode,expected", [
    (True, "live", True), (False, "live", False), (True, "off", False),
])
def test_worker_lifecycle(monkeypatch, enabled: bool, mode: str, expected: bool) -> None:
    worker = Mock()
    thread_factory = Mock(return_value=worker)
    monkeypatch.setattr(main, "Thread", thread_factory)
    monkeypatch.setattr(main, "setup_logging", lambda: None)
    monkeypatch.setattr(main, "engine", SimpleNamespace(dispose=Mock()))
    monkeypatch.setattr(main, "razorpay_mode", lambda: mode)
    monkeypatch.setattr(main, "settings", SimpleNamespace(
        SEMANTIC_SEARCH_ENABLED=False,
        EMAIL_PROVIDER="off",
        RAZORPAY_RECONCILIATION_ENABLED=enabled,
    ))

    async def run_lifespan() -> None:
        async with main.lifespan(main.app):
            assert worker.start.called is expected

    asyncio.run(run_lifespan())
    assert thread_factory.called is expected
    if expected:
        assert thread_factory.call_args.kwargs["target"] is payment_reconciliation.run
        assert thread_factory.call_args.kwargs["kwargs"]["stop_event"].is_set()
        worker.join.assert_called_once_with(timeout=20)


def test_background_rechecks_settle_release_and_flag_pending_payments(
    client: TestClient,
    db_session: Session,
    db_connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
    catalog_book_with_copy: dict,
    librarian_token: str,
) -> None:
    monkeypatch.setattr(settings, "RAZORPAY_MODE", "test")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_local")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "local-api-secret")
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "local-webhook-secret")
    monkeypatch.setattr(payment_reconciliation, "SessionLocal", lambda: (
        TestingSessionLocal(bind=db_connection)
    ))
    now = utc_now()
    clock = now
    monkeypatch.setattr("app.services.fine_payment_service.utc_now", lambda: clock)
    copy_id = UUID(catalog_book_with_copy["copy_id"])
    first_student = UUID(catalog_book_with_copy["student_id"])
    second_student = db_session.scalar(
        select(User.id).where(User.email == "student2@library.local")
    )
    assert second_student is not None
    staff = {"Authorization": f"Bearer {librarian_token}"}

    def add_checkout(student_id, link_id, expires_at, *, mode="test", fine_amount="10.00"):
        loan = Transaction(
            book_copy_id=copy_id, student_id=student_id, issued_by=student_id,
            issued_at=now - timedelta(days=20), due_at=now.date() - timedelta(days=5),
            status=TransactionStatus.RETURNED, returned_at=now - timedelta(minutes=25),
        )
        checkout = FinePayment(
            student_id=student_id, mode=mode, status="pending", provider_link_id=link_id,
            amount_paise=1000, checkout_url="https://rzp.io/test", expires_at=expires_at,
            next_recheck_at=clock, created_at=now - timedelta(minutes=20),
        )
        db_session.add_all([loan, checkout])
        db_session.flush()
        fine = Fine(transaction_id=loan.id, amount=Decimal(fine_amount), reason="Overdue return")
        db_session.add(fine)
        db_session.flush()
        db_session.add(FinePaymentItem(payment_id=checkout.id, fine_id=fine.id, amount_paise=1000))
        db_session.commit()
        return checkout, fine

    paid, paid_fine = add_checkout(first_student, "plink_Paid", now + timedelta(minutes=15))
    expired, expired_fine = add_checkout(
        second_student, "plink_Expired", now - timedelta(minutes=1),
    )
    references = {paid.provider_link_id: paid.id.hex, expired.provider_link_id: expired.id.hex}
    calls = []

    def provider(method, path):
        assert method == "GET"
        link_id = path.split("/")[-1]
        calls.append(link_id)
        if link_id == "plink_Paid" and clock == now:
            raise HTTPException(status_code=502, detail="Temporary provider failure")
        result = {
            "id": link_id, "reference_id": references[link_id], "amount": 1000, "currency": "INR",
        }
        if link_id == "plink_Expired":
            return {**result, "status": "expired", "amount_paid": 0}
        if link_id == "plink_Stale":
            return {**result, "status": "created", "amount_paid": 0}
        return {
            **result, "status": "paid", "amount_paid": 1000,
            "payments": [{
                "status": "captured", "payment_id": f"pay_{link_id.removeprefix('plink_')}",
                "amount": 1000, "method": "upi", "created_at": int(now.timestamp()),
            }],
        }

    monkeypatch.setattr("app.services.fine_payment_service.razorpay_request", provider)
    stop = Event()
    assert payment_reconciliation.reconcile_due_payments(stop) == 2
    db_session.expire_all()
    assert paid.status == "pending" and not paid_fine.paid
    assert paid.next_recheck_at == now + timedelta(minutes=2)
    assert expired.status == "expired" and expired.next_recheck_at is None
    assert not expired_fine.paid
    assert payment_reconciliation.reconcile_due_payments(stop) == 0

    clock = now + timedelta(minutes=2)
    conflict, conflict_fine = add_checkout(
        second_student, "plink_Conflict", now + timedelta(minutes=15), fine_amount="12.00",
    )
    references[conflict.provider_link_id] = conflict.id.hex
    assert payment_reconciliation.reconcile_due_payments(stop) == 2
    db_session.expire_all()
    assert paid.status == "paid" and paid.next_recheck_at is None
    assert paid_fine.paid and paid_fine.payment_method == "UPI"
    assert conflict.status == "pending" and conflict.next_recheck_at is None
    assert not conflict_fine.paid
    assert db_session.scalar(select(func.count()).select_from(Notification).where(
        Notification.event_key == f"fine-checkout-paid:{paid.id}"
    )) == 1
    assert db_session.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "FINE_PAID", AuditLog.entity_id == str(paid.id)
    )) == 1

    stale, _ = add_checkout(first_student, "plink_Stale", now - timedelta(days=2), mode="live")
    references[stale.provider_link_id] = stale.id.hex
    assert payment_reconciliation.reconcile_due_payments(stop) == 0
    assert calls.count("plink_Paid") == 2
    assert calls.count("plink_Conflict") == 1
    assert "plink_Stale" not in calls

    monkeypatch.setattr(settings, "RAZORPAY_MODE", "live")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_live_local")
    assert payment_reconciliation.reconcile_due_payments(stop) == 1
    db_session.expire_all()
    assert stale.status == "pending" and stale.next_recheck_at is None
    assert payment_reconciliation.reconcile_due_payments(stop) == 0
    summary = client.get("/api/v1/fines/payments/summary", headers=staff)
    assert summary.json()["needs_attention"] == 2
    needs_attention = client.get(
        "/api/v1/fines/payments", headers=staff, params={"status": "needs_attention"},
    ).json()["items"]
    assert {item["id"] for item in needs_attention} == {str(conflict.id), str(stale.id)}
    assert all(item["needs_attention"] for item in needs_attention)
