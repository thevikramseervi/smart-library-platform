"""Create and reconcile grouped UPI fine payments."""

import re
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models.fine import Fine
from app.models.fine_payment import FinePayment, FinePaymentItem
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.schemas.fine_payment import FineCheckoutResponse, FineCheckoutState
from app.services.audit_log_service import AuditLogService
from app.services.notification_service import NotificationService
from app.services.razorpay_client import razorpay_mode, razorpay_request


class FinePaymentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.mode = razorpay_mode()

    def _latest(self, student_id: UUID) -> FinePayment | None:
        return self.db.scalar(
            select(FinePayment)
            .where(FinePayment.student_id == student_id, FinePayment.mode == self.mode)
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
        if self.mode == "off":
            return FineCheckoutState(mode="off")
        checkout = self._latest(student_id)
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
        checkout_id = uuid4()
        expires_at = utc_now() + timedelta(minutes=20)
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
                    "checkout": {"method": {"upi": 1, "card": 0, "netbanking": 0, "wallet": 0}}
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
        ):
            raise HTTPException(status_code=502, detail="Unexpected payment provider response.")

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
        self.db.commit()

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
        payments = link.get("payments") or []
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
            payment_id = captures[0]["payment_id"]
            method = "ONLINE"
            try:
                payment = razorpay_request("GET", f"payments/{payment_id}")
                if (
                    payment.get("id") == payment_id
                    and payment.get("status") == "captured"
                    and payment.get("amount") == checkout.amount_paise
                    and payment.get("currency") == "INR"
                    and payment.get("method") == "upi"
                ):
                    method = "UPI"
            except HTTPException:
                # A method lookup failure must not prevent a verified payment from settling.
                pass
            self._settle(checkout, payment_id, method)

    def _settle(self, checkout: FinePayment, provider_payment_id: str, method: str) -> None:
        items = self._items(checkout)
        amounts = {item.fine_id: item.amount_paise for item in items}
        fines = self._lock_fines(checkout.student_id, list(amounts))
        if len(fines) != len(items) or any(
            fine.paid
            or status == TransactionStatus.ISSUED
            or int(fine.amount * 100) != amounts[fine.id]
            for fine, status in fines
        ):
            raise HTTPException(status_code=409, detail="Payment needs staff reconciliation.")

        now = utc_now()
        for fine, _ in fines:
            fine.paid = True
            fine.paid_at = now
            fine.payment_method = method
        checkout.status = "paid"
        checkout.paid_at = now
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
                "fine_ids": [str(item.fine_id) for item in items],
            },
        )
