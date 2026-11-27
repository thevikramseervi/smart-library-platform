"""Grouped fine checkout with a simulated Razorpay API."""

import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.config import settings
from app.models.fine import Fine
from app.models.transaction import Transaction, TransactionStatus

CHECKOUT = "/api/v1/fines/payments/checkout"
WEBHOOK = "/api/v1/fines/payments/webhook"


def test_checkout_pays_only_the_selected_finalized_charges(
    client: TestClient,
    db_session: Session,
    monkeypatch: MonkeyPatch,
    catalog_book_with_copy: dict,
    student_token: str,
    librarian_token: str,
) -> None:
    monkeypatch.setattr(settings, "RAZORPAY_MODE", "test")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_local")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "local-api-secret")
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "local-webhook-secret")
    student_id = UUID(catalog_book_with_copy["student_id"])
    copy_id = UUID(catalog_book_with_copy["copy_id"])
    now = utc_now()
    student = {"Authorization": f"Bearer {student_token}"}
    staff = {"Authorization": f"Bearer {librarian_token}"}
    fines = []
    for amount, kind in (("20.00", "OVERDUE"), ("50.25", "REPLACEMENT"), ("100.00", "OVERDUE")):
        loan = Transaction(
            book_copy_id=copy_id,
            student_id=student_id,
            issued_by=student_id,
            issued_at=now - timedelta(days=20),
            due_at=now.date() - timedelta(days=5),
            status=TransactionStatus.LOST if kind == "REPLACEMENT" else TransactionStatus.RETURNED,
            returned_at=now if kind == "OVERDUE" else None,
            lost_at=now if kind == "REPLACEMENT" else None,
        )
        db_session.add(loan)
        db_session.flush()
        fine = Fine(transaction_id=loan.id, amount=Decimal(amount), reason=kind, kind=kind)
        db_session.add(fine)
        db_session.flush()
        fines.append(str(fine.id))

    remote = {}
    creations = 0

    def provider(method, path, payload=None):
        nonlocal creations
        if method == "POST" and path == "payment_links":
            creations += 1
            assert payload["amount"] == (7025 if creations == 1 else 10000)
            assert payload["accept_partial"] is False
            remote.update(
                id=f"plink_Test{creations}",
                short_url=f"https://rzp.io/rzp/Test{creations}",
                reference_id=payload["reference_id"],
                amount=payload["amount"],
                amount_paid=0,
                currency="INR",
                status="created",
                payments=[],
            )
        elif method == "POST":
            assert path == f"payment_links/{remote['id']}/cancel"
            remote["status"] = "cancelled"
        else:
            assert path == f"payment_links/{remote['id']}"
        return dict(remote)

    monkeypatch.setattr("app.services.fine_payment_service.razorpay_request", provider)
    assert client.post(CHECKOUT, headers=staff, json={"fine_ids": fines[:2]}).status_code == 403
    assert (
        client.post(CHECKOUT, headers=student, json={"fine_ids": [fines[0], fines[0]]}).status_code
        == 422
    )
    payload = {"fine_ids": fines[:2]}
    started = client.post(CHECKOUT, headers=student, json=payload)
    assert started.status_code == 200
    checkout = started.json()
    assert checkout["amount_paise"] == 7025
    assert set(checkout["fine_ids"]) == set(fines[:2])
    assert client.post(CHECKOUT, headers=student, json=payload).json()["id"] == checkout["id"]
    assert creations == 1
    assert client.post(CHECKOUT, headers=student, json={"fine_ids": fines[1:]}).status_code == 409
    assert client.post(f"/api/v1/fines/{fines[0]}/pay", headers=staff).status_code == 409

    # A failed payment attempt leaves the reusable link open and both fines unpaid.
    remote["payments"] = [{"status": "failed", "amount": 7025}]
    assert client.get(CHECKOUT, headers=student).json()["checkout"]["status"] == "pending"
    assert not db_session.get(Fine, fines[0]).paid

    body = json.dumps(
        {
            "event": "payment_link.paid",
            "payload": {"payment_link": {"entity": {"id": "plink_Test1"}}},
        }
    ).encode()
    signature = hmac.new(
        settings.RAZORPAY_WEBHOOK_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    assert (
        client.post(WEBHOOK, content=body, headers={"X-Razorpay-Signature": "bad"}).status_code
        == 401
    )
    remote.update(
        status="paid",
        amount_paid=7025,
        payments=[
            {"status": "captured", "amount": 1, "payment_id": "pay_Test1"},
        ],
    )
    webhook_headers = {"X-Razorpay-Signature": signature}
    assert client.post(WEBHOOK, content=body, headers=webhook_headers).status_code == 502
    assert not db_session.get(Fine, fines[0]).paid

    remote["payments"][0]["amount"] = 7025
    for _ in range(2):
        assert client.post(WEBHOOK, content=body, headers=webhook_headers).status_code == 204
    confirmed = client.get(CHECKOUT, headers=student).json()["checkout"]
    assert confirmed["status"] == "paid"
    assert confirmed["checkout_url"] is None
    db_session.expire_all()
    assert [db_session.get(Fine, fine_id).paid for fine_id in fines] == [True, True, False]

    remaining = client.post(CHECKOUT, headers=student, json={"fine_ids": [fines[2]]})
    assert remaining.status_code == 200
    cancelled = client.post(f"{CHECKOUT}/{remaining.json()['id']}/cancel", headers=student)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert not db_session.get(Fine, fines[2]).paid
    assert client.post(f"/api/v1/fines/{fines[2]}/pay", headers=staff).status_code == 200
