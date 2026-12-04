"""Fine endpoints."""

import hashlib
import hmac
import json
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user, get_db, require_roles
from app.core.config import settings
from app.models.user import User
from app.schemas.fine import (
    FinePaymentRequest,
    FineReceipt,
    FineResponse,
    StudentFineBalanceResponse,
)
from app.schemas.fine_payment import (
    FineCheckoutRequest,
    FineCheckoutResponse,
    FineCheckoutState,
    StaffFinePayment,
    StaffPaymentDetails,
    StaffPaymentSummary,
)
from app.schemas.pagination import PaginatedResponse
from app.services.fine_payment_service import FinePaymentService
from app.services.fine_service import FineService

router = APIRouter()


def get_fine_service(db: Session = Depends(get_db)) -> FineService:
    """Provide a FineService for the current request."""
    return FineService(db)


@router.get("/me", response_model=list[FineResponse])
def list_my_fines(
    current_user: User = Depends(get_current_user),
    service: FineService = Depends(get_fine_service),
) -> list[FineResponse]:
    """List fines for the authenticated student."""
    return service.list_my_fines(current_user)


@router.get("/payments/checkout", response_model=FineCheckoutState)
def get_fine_checkout(
    response: Response,
    student: User = Depends(require_roles("STUDENT")),
    db: Session = Depends(get_db),
) -> FineCheckoutState:
    response.headers["Cache-Control"] = "no-store"
    return FinePaymentService(db).get_state(student.id)


@router.post("/payments/checkout", response_model=FineCheckoutResponse)
def start_fine_checkout(
    payload: FineCheckoutRequest,
    student: User = Depends(require_roles("STUDENT")),
    db: Session = Depends(get_db),
) -> FineCheckoutResponse:
    return FinePaymentService(db).create_checkout(
        student.id, payload.fine_ids, settings.RAZORPAY_RETURN_URL
    )


@router.post("/payments/checkout/{checkout_id}/cancel", response_model=FineCheckoutResponse)
def cancel_fine_checkout(
    checkout_id: UUID,
    student: User = Depends(require_roles("STUDENT")),
    db: Session = Depends(get_db),
) -> FineCheckoutResponse:
    return FinePaymentService(db).cancel_checkout(student.id, checkout_id)


@router.post("/payments/webhook", status_code=204)
async def fine_payment_webhook(
    request: Request,
    signature: str = Header(default="", alias="X-Razorpay-Signature"),
    db: Session = Depends(get_db),
) -> Response:
    service = FinePaymentService(db)
    if service.mode == "off":
        raise HTTPException(status_code=404, detail="Payment webhook is unavailable.")

    raw = await request.body()
    expected = hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")
    try:
        event = json.loads(raw)
        if event["event"] not in {
            "payment_link.paid",
            "payment_link.cancelled",
            "payment_link.expired",
        }:
            return Response(status_code=204)
        link_id = event["payload"]["payment_link"]["entity"]["id"]
        if not isinstance(link_id, str):
            raise ValueError("Invalid payment link ID")
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=400, detail="Invalid webhook payload.") from exc

    await run_in_threadpool(service.reconcile_webhook, link_id)
    return Response(status_code=204)


@router.get("/payments", response_model=PaginatedResponse[StaffFinePayment])
def list_online_payments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, min_length=1, max_length=100),
    start_date: date | None = None,
    end_date: date | None = None,
    date_field: Literal["created", "paid"] = "created",
    status_filter: Literal[
        "pending", "paid", "cancelled", "expired", "needs_attention", "paid_today"
    ] | None = Query(default=None, alias="status"),
    _staff: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[StaffFinePayment]:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="Start date must be on or before end date.")
    return FinePaymentService(db).list_staff_payments(
        page, page_size, q, status_filter, start_date, end_date, date_field
    )


@router.get("/payments/summary", response_model=StaffPaymentSummary)
def online_payment_summary(
    _staff: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    db: Session = Depends(get_db),
) -> StaffPaymentSummary:
    return FinePaymentService(db).staff_payment_summary()


@router.get("/payments/{payment_id}", response_model=StaffPaymentDetails)
def get_online_payment(
    payment_id: UUID,
    _staff: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    db: Session = Depends(get_db),
) -> StaffPaymentDetails:
    return FinePaymentService(db).get_staff_payment(payment_id)


@router.post("/payments/{payment_id}/recheck", response_model=StaffFinePayment)
def recheck_online_payment(
    payment_id: UUID,
    _staff: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    db: Session = Depends(get_db),
) -> StaffFinePayment:
    return FinePaymentService(db).recheck_staff_payment(payment_id)


@router.get("/student-balances", response_model=PaginatedResponse[StudentFineBalanceResponse])
def list_student_fine_balances(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, min_length=1, max_length=100),
    _current_user: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    service: FineService = Depends(get_fine_service),
) -> PaginatedResponse[StudentFineBalanceResponse]:
    """Return unpaid fine totals grouped by student for staff."""
    return service.list_student_balances(page=page, page_size=page_size, q=q)


@router.get("", response_model=PaginatedResponse[FineResponse])
def list_fines(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    paid: bool | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, min_length=1, max_length=100),
    _current_user: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    service: FineService = Depends(get_fine_service),
) -> PaginatedResponse[FineResponse]:
    """List fines for staff."""
    return service.list_fines(
        page=page,
        page_size=page_size,
        paid=paid,
        student_id=student_id,
        q=q,
    )


@router.get("/{fine_id}/receipt", response_model=FineReceipt)
def get_fine_receipt(
    fine_id: UUID,
    response: Response,
    current_user: User = Depends(require_roles("STUDENT", "LIBRARIAN", "ADMIN")),
    service: FineService = Depends(get_fine_service),
) -> FineReceipt:
    response.headers["Cache-Control"] = "no-store"
    return service.get_receipt(fine_id, current_user)


@router.post("/{fine_id}/pay", response_model=FineResponse)
def mark_fine_paid(
    fine_id: UUID,
    payload: FinePaymentRequest = FinePaymentRequest(),
    current_user: User = Depends(require_roles("ADMIN", "LIBRARIAN")),
    service: FineService = Depends(get_fine_service),
) -> FineResponse:
    """Mark a fine as paid."""
    return service.mark_paid(fine_id, current_user, payload.payment_method)
