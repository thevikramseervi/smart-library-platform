"""Staff loss resolution and replacement charges."""

from datetime import timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models.transaction import Transaction
from app.services.fine_service import FineService


def test_declaring_loss_finalizes_overdue_and_records_separate_charge(
    client: TestClient,
    db_session: Session,
    librarian_token: str,
    student_token: str,
    catalog_book_with_copy: dict,
) -> None:
    staff = {"Authorization": f"Bearer {librarian_token}"}
    student = {"Authorization": f"Bearer {student_token}"}
    copy = catalog_book_with_copy
    issued = client.post(
        "/api/v1/transactions/issue",
        headers=staff,
        json={"book_copy_id": copy["copy_id"], "student_id": copy["student_id"]},
    )
    assert issued.status_code == 201
    loan_id = issued.json()["id"]
    loan = db_session.get(Transaction, loan_id)
    assert loan is not None
    now = utc_now()
    loan.issued_at = now - timedelta(days=20)
    loan.due_at = now.date() - timedelta(days=3)
    db_session.flush()
    policy = FineService(db_session).get_active_policy()
    overdue_at_report = min(policy.daily_overdue_fine_rate, policy.max_fine_amount)

    # Materialize today's balance before recording an earlier loss report.
    client.get("/api/v1/fines/me", headers=student).raise_for_status()

    endpoint = f"/api/v1/transactions/{loan_id}/declare-lost"
    payload = {
        "reported_on": (now.date() - timedelta(days=2)).isoformat(),
        "replacement_charge": "725.50",
    }
    assert client.post(endpoint, headers=student, json=payload).status_code == 403
    missing_amount = client.post(
        endpoint, headers=staff, json={"reported_on": payload["reported_on"]}
    )
    assert missing_amount.status_code == 422
    lost = client.post(endpoint, headers=staff, json=payload)
    assert lost.status_code == 200
    assert lost.json()["status"] == "LOST"
    assert lost.json()["returned_at"] is None
    assert client.post(endpoint, headers=staff, json=payload).status_code == 409
    copy_response = client.get(f"/api/v1/book-copies/{copy['copy_id']}", headers=staff)
    assert copy_response.json()["status"] == "LOST"

    history = client.get("/api/v1/transactions/me", headers=student, params={"closed": True})
    assert any(row["id"] == loan_id and row["status"] == "LOST" for row in history.json()["items"])

    fines = client.get("/api/v1/fines/me", headers=student)
    charges = [item for item in fines.json() if item["transaction_id"] == loan_id]
    assert all(not item["is_accruing"] and not item["paid"] for item in charges)
    replacement = next(item for item in charges if item["reason"] == "Lost book replacement charge")
    assert Decimal(replacement["amount"]) == Decimal("725.50")
    assert sum(Decimal(item["amount"]) for item in charges) == Decimal("725.50") + overdue_at_report

    paid = client.post(f"/api/v1/fines/{replacement['id']}/pay", headers=staff)
    assert paid.status_code == 200
    assert paid.json()["paid"] is True
