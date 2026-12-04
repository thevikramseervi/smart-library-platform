"""Create and reconcile grouped online fine payments."""

import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.sql import contains_pattern
from app.models.book import Book
from app.models.book_copy import BookCopy
from app.models.fine import Fine
from app.models.fine_payment import FinePayment, FinePaymentItem
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.schemas.fine_payment import (
    FineCheckoutResponse,
    FineCheckoutState,
    StaffFinePayment,
    StaffPaymentDetails,
    StaffPaymentItem,
    StaffPaymentSummary,
)
from app.schemas.pagination import PaginatedResponse
from app.services.audit_log_service import AuditLogService
from app.services.notification_service import NotificationService
from app.services.razorpay_client import razorpay_mode, razorpay_request

_MIN_CHECKOUT_PAISE = 100
_PAYMENT_METHODS = {"upi": "UPI", "card": "CARD", "netbanking": "NETBANKING"}
_RECHECK_INTERVAL = timedelta(minutes=2)
_OVERDUE_RECHECK_INTERVAL = timedelta(minutes=10)
_RECHECK_AFTER_EXPIRY = timedelta(hours=24)
logger = logging.getLogger(__name__)


class FinePaymentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.mode = razorpay_mode()

    def _needs_attention(self, now: datetime) -> ColumnElement[bool]:
        return (FinePayment.status == "pending") & or_(
            FinePayment.expires_at <= now,
            FinePayment.next_recheck_at.is_(None),
            FinePayment.mode != self.mode,
        )

    def _staff_response(self, payment: FinePayment, student: User) -> StaffFinePayment:
        return StaffFinePayment(
            id=payment.id,
            student_name=f"{student.first_name} {student.last_name}".strip(),
            student_code=student.student_code,
            student_email=student.email,
            amount_paise=payment.amount_paise,
            mode=payment.mode,
            status=payment.status,
            provider_link_id=payment.provider_link_id,
            provider_payment_id=payment.provider_payment_id,
            created_at=payment.created_at,
            paid_at=payment.paid_at,
            can_recheck=payment.status == "pending" and payment.mode == self.mode,
            needs_attention=payment.status == "pending" and (
                payment.expires_at <= utc_now()
                or payment.next_recheck_at is None
                or payment.mode != self.mode
            ),
        )

    def staff_payment_summary(self) -> StaffPaymentSummary:
        now = utc_now()
        start_of_day = datetime.combine(now.date(), time.min, tzinfo=UTC)
        pending = FinePayment.status == "pending"
        paid_today = (
            (FinePayment.status == "paid")
            & (FinePayment.paid_at >= start_of_day)
            & (FinePayment.paid_at < start_of_day + timedelta(days=1))
        )
        row = self.db.execute(
            select(
                func.count().filter(pending),
                func.count().filter(self._needs_attention(now)),
                func.count().filter(paid_today),
            )
        ).one()
        return StaffPaymentSummary(pending=row[0], needs_attention=row[1], paid_today=row[2])

    def list_staff_payments(
        self,
        page: int,
        page_size: int,
        query: str | None,
        status_filter: str | None,
        start_date: date | None = None,
        end_date: date | None = None,
        date_field: str = "created",
    ) -> PaginatedResponse[StaffFinePayment]:
        statement = select(FinePayment, User).join(User, FinePayment.student_id == User.id)
        if status_filter == "needs_attention":
            statement = statement.where(self._needs_attention(utc_now()))
        elif status_filter == "paid_today":
            start_of_day = datetime.combine(utc_now().date(), time.min, tzinfo=UTC)
            statement = statement.where(
                FinePayment.status == "paid",
                FinePayment.paid_at >= start_of_day,
                FinePayment.paid_at < start_of_day + timedelta(days=1),
            )
        elif status_filter:
            statement = statement.where(FinePayment.status == status_filter)
        timestamp = FinePayment.paid_at if date_field == "paid" else FinePayment.created_at
        if start_date:
            statement = statement.where(
                timestamp >= datetime.combine(start_date, time.min, tzinfo=UTC)
            )
        if end_date and end_date < date.max:
            statement = statement.where(
                timestamp < datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=UTC)
            )
        elif end_date:
            statement = statement.where(timestamp.is_not(None))
        if query:
            pattern = contains_pattern(query)
            statement = statement.where(
                or_(
                    User.first_name.ilike(pattern),
                    User.last_name.ilike(pattern),
                    func.concat(User.first_name, " ", User.last_name).ilike(pattern),
                    User.student_code.ilike(pattern),
                    User.email.ilike(pattern),
                    FinePayment.provider_link_id.ilike(pattern),
                    FinePayment.provider_payment_id.ilike(pattern),
                )
            )
        total = self.db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        rows = self.db.execute(
            statement.order_by(
                timestamp.desc().nulls_last(), FinePayment.created_at.desc(), FinePayment.id.desc()
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return PaginatedResponse.create(
            [self._staff_response(payment, student) for payment, student in rows],
            total,
            page,
            page_size,
        )

    def get_staff_payment(self, payment_id: UUID) -> StaffPaymentDetails:
        result = self.db.execute(
            select(FinePayment, User)
            .join(User, FinePayment.student_id == User.id)
            .where(FinePayment.id == payment_id)
        ).one_or_none()
        if result is None:
            raise HTTPException(status_code=404, detail="Payment not found.")
        payment, student = result
        rows = self.db.execute(
            select(FinePaymentItem, Fine, BookCopy, Book)
            .join(Fine, FinePaymentItem.fine_id == Fine.id)
            .join(Transaction, Fine.transaction_id == Transaction.id)
            .join(BookCopy, Transaction.book_copy_id == BookCopy.id)
            .join(Book, BookCopy.book_id == Book.id)
            .where(FinePaymentItem.payment_id == payment.id)
            .order_by(Book.title, BookCopy.inventory_code, Fine.id)
        ).all()
        items = [
            StaffPaymentItem(
                fine_id=fine.id,
                book_title=book.title,
                inventory_code=copy.inventory_code,
                reason=fine.reason,
                amount_paise=item.amount_paise,
                fine_paid=fine.paid,
            )
            for item, fine, copy, book in rows
        ]
        return StaffPaymentDetails(
            **self._staff_response(payment, student).model_dump(),
            expires_at=payment.expires_at,
            items=items,
        )

    def recheck_staff_payment(self, payment_id: UUID) -> StaffFinePayment:
        self._require_enabled()
        payment = self.db.scalar(
            select(FinePayment).where(FinePayment.id == payment_id).with_for_update()
        )
        if payment is None:
            raise HTTPException(status_code=404, detail="Payment not found.")
        if payment.mode != self.mode:
            raise HTTPException(
                status_code=409,
                detail="This payment belongs to a different payment mode.",
            )
        if payment.status == "pending":
            self._refresh(payment)
        student = self.db.get(User, payment.student_id)
        assert student is not None
        result = self._staff_response(payment, student)
        self.db.commit()
        return result

    def _latest(self, student_id: UUID) -> FinePayment | None:
        return self.db.scalar(
            select(FinePayment)
            .where(
                FinePayment.student_id == student_id,
                or_(FinePayment.mode == self.mode, FinePayment.status == "pending"),
            )
            .order_by(
                (FinePayment.status == "pending").desc(),
                FinePayment.created_at.desc(),
                FinePayment.id.desc(),
            )
            .limit(1)
            .with_for_update()
        )

    def _items(self, checkout: FinePayment) -> list[FinePaymentItem]:
        return list(
            self.db.scalars(
                select(FinePaymentItem)
                .where(FinePaymentItem.payment_id == checkout.id)
                .order_by(FinePaymentItem.fine_id)
            )
        )

    def _response(self, checkout: FinePayment) -> FineCheckoutResponse:
        return FineCheckoutResponse(
            id=checkout.id,
            fine_ids=[item.fine_id for item in self._items(checkout)],
            amount_paise=checkout.amount_paise,
            status=checkout.status,
            checkout_url=checkout.checkout_url if checkout.status == "pending" else None,
            expires_at=checkout.expires_at,
        )

    def _require_enabled(self) -> None:
        if self.mode == "off":
            raise HTTPException(status_code=503, detail="Online fine payments are unavailable.")

    def _lock_fines(
        self, student_id: UUID, fine_ids: list[UUID]
    ) -> list[tuple[Fine, TransactionStatus]]:
        rows = self.db.execute(
            select(Fine, Transaction.status)
            .join(Transaction, Transaction.id == Fine.transaction_id)
            .where(Fine.id.in_(fine_ids), Transaction.student_id == student_id)
            .order_by(Fine.id)
            .with_for_update(of=Fine)
        ).all()
        return [(fine, status) for fine, status in rows]

    def get_state(self, student_id: UUID) -> FineCheckoutState:
        checkout = self._latest(student_id)
        if checkout and checkout.mode != self.mode:
            return FineCheckoutState(mode=self.mode, blocked_by_pending_checkout=True)
        if checkout and checkout.status == "pending":
            self._refresh(checkout)
        result = FineCheckoutState(
            mode=self.mode, checkout=self._response(checkout) if checkout else None
        )
        self.db.commit()
        return result

    def create_checkout(
        self, student_id: UUID, fine_ids: list[UUID], callback_url: str
    ) -> FineCheckoutResponse:
        self._require_enabled()
        if len(fine_ids) != len(set(fine_ids)):
            raise HTTPException(status_code=422, detail="Select each charge only once.")

        # Serialize all checkout creation for a student, even across different selections.
        self.db.execute(
            select(User.id).where(User.id == student_id).with_for_update(key_share=True)
        )
        checkout = self._latest(student_id)
        if checkout and checkout.status == "pending":
            if checkout.mode != self.mode:
                raise HTTPException(
                    status_code=409,
                    detail="A previous online checkout needs review. Contact the circulation desk.",
                )
            self._refresh(checkout)
            if checkout.status == "pending":
                result = self._response(checkout)
                if set(result.fine_ids) != set(fine_ids):
                    raise HTTPException(
                        status_code=409, detail="Finish or cancel your current payment first."
                    )
                self.db.commit()
                return result
            # Retain a reconciled result even if the new selection is no longer payable.
            self.db.flush()

        fines = self._lock_fines(student_id, fine_ids)
        if len(fines) != len(fine_ids) or any(
            fine.paid or fine.amount <= 0 or status == TransactionStatus.ISSUED
            for fine, status in fines
        ):
            self.db.commit()
            raise HTTPException(
                status_code=409, detail="Some selected charges are no longer payable."
            )

        charges = [(fine.id, int(fine.amount * 100)) for fine, _ in fines]
        total = sum(amount for _, amount in charges)
        if total < _MIN_CHECKOUT_PAISE:
            self.db.commit()
            raise HTTPException(status_code=422, detail="Online payments start at ₹1.00.")
        checkout_id = uuid4()
        expires_at = utc_now() + timedelta(minutes=20)
        try:
            link_id, url = self._create_provider_link(checkout_id, total, expires_at, callback_url)
        except HTTPException:
            # A new link failure must not undo verification of the previous checkout.
            self.db.commit()
            raise

        checkout = FinePayment(
            id=checkout_id,
            student_id=student_id,
            mode=self.mode,
            amount_paise=total,
            status="pending",
            provider_link_id=link_id,
            checkout_url=url,
            expires_at=expires_at,
        )
        self.db.add(checkout)
        self.db.flush()
        self.db.add_all(
            [
                FinePaymentItem(payment_id=checkout_id, fine_id=fine_id, amount_paise=amount)
                for fine_id, amount in charges
            ]
        )
        self.db.flush()
        response = self._response(checkout)
        self.db.commit()
        return response

    @staticmethod
    def _create_provider_link(
        checkout_id: UUID, total: int, expires_at: datetime, callback_url: str,
    ) -> tuple[str, str]:
        """Return a verified, full-amount Razorpay checkout link."""
        result = razorpay_request(
            "POST",
            "payment_links",
            {
                "reference_id": checkout_id.hex,
                "amount": total,
                "currency": "INR",
                "accept_partial": False,
                "description": "Library fine payment",
                "expire_by": int(expires_at.timestamp()),
                "notify": {"sms": False, "email": False},
                "reminder_enable": False,
                "callback_url": callback_url,
                "callback_method": "get",
                "options": {
                    "checkout": {
                        "config": {
                            "display": {
                                "blocks": {
                                    "library_payments": {
                                        "name": "Payment methods",
                                        "instruments": [
                                            {"method": "upi"},
                                            {"method": "card"},
                                            {"method": "netbanking"},
                                        ],
                                    }
                                },
                                "sequence": ["block.library_payments"],
                                "preferences": {"show_default_blocks": False},
                            }
                        }
                    }
                },
            },
        )
        link_id = result.get("id")
        url = result.get("short_url")
        if (
            not isinstance(link_id, str)
            or not re.fullmatch(r"plink_[a-zA-Z0-9]+", link_id)
            or not isinstance(url, str)
            or not re.fullmatch(r"https://(?:rzp\.io|rzp\.in)/[a-zA-Z0-9/_-]+", url)
            or result.get("reference_id") != checkout_id.hex
            or result.get("status") != "created"
            or result.get("amount") != total
            or result.get("currency") != "INR"
            or result.get("accept_partial") is True
        ):
            raise HTTPException(status_code=502, detail="Unexpected payment provider response.")
        return link_id, url

    def cancel_checkout(self, student_id: UUID, checkout_id: UUID) -> FineCheckoutResponse:
        self._require_enabled()
        checkout = self.db.scalar(
            select(FinePayment)
            .where(
                FinePayment.id == checkout_id,
                FinePayment.student_id == student_id,
                FinePayment.mode == self.mode,
            )
            .with_for_update()
        )
        if checkout is None:
            raise HTTPException(status_code=404, detail="Payment not found.")
        if checkout.status == "pending":
            self._refresh(checkout)
        if checkout.status == "pending":
            path = f"payment_links/{checkout.provider_link_id}/cancel"
            try:
                self._apply_status(checkout, razorpay_request("POST", path))
            except HTTPException:
                # Payment may have completed just before Razorpay received the cancellation.
                self._refresh(checkout)
                if checkout.status == "pending":
                    raise
        if checkout.status == "pending":
            raise HTTPException(
                status_code=409, detail="Cancellation is awaiting confirmation from Razorpay."
            )
        response = self._response(checkout)
        self.db.commit()
        return response

    def reconcile_webhook(self, provider_link_id: str) -> None:
        self._require_enabled()
        checkout = self.db.scalar(
            select(FinePayment)
            .where(
                FinePayment.provider_link_id == provider_link_id,
                FinePayment.mode == self.mode,
            )
            .with_for_update()
        )
        if checkout and checkout.status == "pending":
            self._refresh(checkout)
            if checkout.status == "pending":
                raise HTTPException(
                    status_code=503, detail="Payment status is awaiting confirmation."
                )
        self.db.commit()

    def reconcile_next_due_payment(self) -> bool:
        """Check one due checkout while excluding concurrent settlement of the same row."""
        if self.mode == "off":
            return False
        checkout = self.db.scalar(
            select(FinePayment)
            .where(
                FinePayment.mode == self.mode,
                FinePayment.status == "pending",
                FinePayment.next_recheck_at <= utc_now(),
            )
            .order_by(FinePayment.next_recheck_at, FinePayment.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if checkout is None:
            return False

        needs_review = False
        try:
            with self.db.begin_nested():
                self._refresh(checkout)
        except HTTPException as exc:
            needs_review = exc.status_code == 409
            logger.warning(
                "Payment recheck returned HTTP %s for checkout %s", exc.status_code, checkout.id,
            )
        except IntegrityError:
            # Keep the reservation and let staff resolve conflicting settlement records.
            needs_review = True
            logger.error("Payment recheck needs review for checkout %s", checkout.id)

        now = utc_now()
        expiry_limit = checkout.expires_at + _RECHECK_AFTER_EXPIRY
        if checkout.status != "pending" or needs_review or now >= expiry_limit:
            checkout.next_recheck_at = None
        else:
            interval = _RECHECK_INTERVAL if now < checkout.expires_at else _OVERDUE_RECHECK_INTERVAL
            checkout.next_recheck_at = min(now + interval, expiry_limit)
        self.db.commit()
        return True

    def _refresh(self, checkout: FinePayment) -> None:
        self._apply_status(
            checkout, razorpay_request("GET", f"payment_links/{checkout.provider_link_id}")
        )

    def _apply_status(self, checkout: FinePayment, link: dict) -> None:
        if (
            link.get("id") != checkout.provider_link_id
            or link.get("reference_id") != checkout.id.hex
            or link.get("amount") != checkout.amount_paise
            or link.get("currency") != "INR"
        ):
            raise HTTPException(status_code=502, detail="Could not verify payment details.")

        status = link.get("status")
        payments = link.get("payments")
        if payments is None:
            payments = []
        if not isinstance(payments, list) or any(not isinstance(item, dict) for item in payments):
            raise HTTPException(status_code=502, detail="Unexpected payment provider response.")
        if status in ("cancelled", "expired") and link.get("amount_paid") == 0:
            # Preserve the reservation while Razorpay reports an unresolved authorization.
            if not any(item.get("status") in {"authorized", "captured"} for item in payments):
                checkout.status = status
        elif status == "paid":
            if link.get("amount_paid") != checkout.amount_paise:
                raise HTTPException(status_code=502, detail="Could not verify captured amount.")
            captures = [item for item in payments if item.get("status") == "captured"]
            if (
                len(captures) != 1
                or captures[0].get("amount") != checkout.amount_paise
                or not isinstance(captures[0].get("payment_id"), str)
                or not re.fullmatch(r"pay_[a-zA-Z0-9]+", captures[0]["payment_id"])
            ):
                raise HTTPException(status_code=502, detail="Could not verify captured payment.")
            capture = captures[0]
            payment_id = capture["payment_id"]
            provider_method, timestamp = capture.get("method"), capture.get("created_at")
            if not isinstance(provider_method, str) or type(timestamp) is not int:
                try:
                    payment = razorpay_request("GET", f"payments/{payment_id}")
                    if (
                        payment.get("id") == payment_id
                        and payment.get("status") == "captured"
                        and payment.get("amount") == checkout.amount_paise
                        and payment.get("currency") == "INR"
                    ):
                        if not isinstance(provider_method, str):
                            provider_method = payment.get("method")
                        if type(timestamp) is not int:
                            timestamp = payment.get("created_at")
                except HTTPException:
                    # Optional metadata must not prevent a verified payment from settling.
                    pass
            method = (
                _PAYMENT_METHODS.get(provider_method, "ONLINE")
                if isinstance(provider_method, str) else "ONLINE"
            )
            now = utc_now()
            paid_at = now
            if (
                type(timestamp) is int
                and int(checkout.created_at.timestamp()) - 60 <= timestamp <= int(now.timestamp())
            ):
                paid_at = datetime.fromtimestamp(timestamp, UTC)
            self._settle(checkout, payment_id, method, paid_at)
        if checkout.status != "pending":
            checkout.next_recheck_at = None

    def _settle(
        self, checkout: FinePayment, provider_payment_id: str, method: str, paid_at: datetime,
    ) -> None:
        items = self._items(checkout)
        amounts = {item.fine_id: item.amount_paise for item in items}
        if not items or sum(amounts.values()) != checkout.amount_paise:
            raise HTTPException(status_code=409, detail="Payment needs staff reconciliation.")
        fines = self._lock_fines(checkout.student_id, list(amounts))
        if len(fines) != len(items) or any(
            fine.paid
            or status == TransactionStatus.ISSUED
            or int(fine.amount * 100) != amounts[fine.id]
            for fine, status in fines
        ):
            raise HTTPException(status_code=409, detail="Payment needs staff reconciliation.")

        for fine, _ in fines:
            fine.paid = True
            fine.paid_at = paid_at
            fine.payment_method = method
        checkout.status = "paid"
        checkout.paid_at = paid_at
        checkout.provider_payment_id = provider_payment_id
        total = Decimal(checkout.amount_paise) / 100
        NotificationService(self.db).create_once(
            user_id=checkout.student_id,
            event_key=f"fine-checkout-paid:{checkout.id}",
            notification_type="FINE_PAID",
            title="Online fine payment confirmed",
            message=f"Your library payment of ₹{total:.2f} was confirmed.",
            link="/circulation/my-fines",
        )
        AuditLogService(self.db).record(
            actor=None,
            action="FINE_PAID",
            entity_type="FINE_PAYMENT",
            entity_id=checkout.id,
            summary=f"Razorpay confirmed ₹{total:.2f} for {len(fines)} library charge(s)",
            details={
                "mode": checkout.mode,
                "student_id": str(checkout.student_id),
                "provider_payment_id": provider_payment_id,
                "payment_method": method,
                "paid_at": paid_at.isoformat(),
                "fine_ids": [str(item.fine_id) for item in items],
            },
        )
