"""Email rendering and the Resend HTTP API adapter."""

from __future__ import annotations

import hashlib
import json
import logging
from html import escape
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.user import User
from app.repositories.email_outbox_repository import EmailOutboxRepository

logger = logging.getLogger(__name__)

_RESEND_ERROR_NAMES = frozenset({
    "application_error",
    "concurrent_idempotent_requests",
    "daily_quota_exceeded",
    "invalid_idempotency_key",
    "invalid_idempotent_request",
    "invalid_permission",
    "missing_api_key",
    "monthly_quota_exceeded",
    "rate_limit_exceeded",
    "restricted_api_key",
    "service_unavailable",
    "suspended_api_key",
    "validation_error",
})


class EmailProviderError(Exception):
    """An email-provider error with retry guidance."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


def _resend_http_error_message(error: HTTPError) -> str:
    """Keep recognized diagnostics without persisting raw response data."""
    summary = f"Resend returned HTTP {error.code}"
    try:
        with error:
            body = error.read(4096)
        if error.code == 403 and body.strip() == b"error code: 1010":
            return f"{summary} (Cloudflare error 1010: client blocked)"
        payload = json.loads(body)
    except (OSError, ValueError, RecursionError):
        return summary

    name = payload.get("name") if isinstance(payload, dict) else None
    if isinstance(name, str) and name in _RESEND_ERROR_NAMES:
        return f"{summary} ({name})"
    return summary


def queue_notification_email(
    db: Session,
    *,
    user: User | None,
    user_id: UUID,
    event_key: str,
    notification_type: str,
    title: str,
    message: str,
    link: str | None,
) -> None:
    """Add the notification email to the same transaction as its in-app event."""
    if settings.EMAIL_PROVIDER == "off" or user is None or not user.email:
        return

    dedupe_key = hashlib.sha256(f"{user_id}:{event_key}".encode()).hexdigest()
    safe_title = escape(title)
    safe_message = escape(message)
    button = ""
    if link and link.startswith("/") and not link.startswith("//"):
        destination = escape(f"{settings.EMAIL_FRONTEND_URL.rstrip('/')}{link}", quote=True)
        button = (
            '<p style="margin:28px 0 0"><a href="'
            f'{destination}" style="display:inline-block;background:#105a42;color:#fff;'
            'padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:600">'
            "Open Smart Library</a></p>"
        )
    html_body = (
        '<div style="margin:0;background:#f6f5ed;padding:32px 16px;color:#17251f;'
        'font-family:Arial,Helvetica,sans-serif"><div style="max-width:560px;margin:auto;'
        'background:#fffefa;border:1px solid #dfe6dd;border-radius:16px;padding:28px">'
        '<p style="margin:0 0 24px;color:#105a42;font-size:13px;font-weight:700;'
        'letter-spacing:1px">SMART LIBRARY</p>'
        f'<h1 style="font-size:22px;line-height:1.3;margin:0 0 16px">{safe_title}</h1>'
        f'<p style="font-size:16px;line-height:1.6;margin:0">{safe_message}</p>'
        f"{button}<p style=\"border-top:1px solid #e4e8e0;margin:28px 0 0;padding-top:16px;"
        'color:#69766f;font-size:12px;line-height:1.5">This is an automated library notice. '
        "You can also review this update in your account.</p></div></div>"
    )
    text_body = f"{title}\n\n{message}"
    if link and link.startswith("/") and not link.startswith("//"):
        text_body += f"\n\nOpen Smart Library: {settings.EMAIL_FRONTEND_URL.rstrip('/')}{link}"

    EmailOutboxRepository(db).enqueue_once(
        dedupe_key=dedupe_key,
        recipient=user.email,
        subject=f"Smart Library: {title}",
        html_body=html_body,
        text_body=text_body,
        event_type=notification_type,
    )


def send_email(
    *,
    dedupe_key: str,
    recipient: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> str:
    """Send one email through Resend and return its provider message id."""
    if settings.EMAIL_PROVIDER != "resend":
        raise EmailProviderError("Email provider is disabled", retryable=False)
    if not settings.RESEND_API_KEY or not settings.EMAIL_FROM:
        raise EmailProviderError("Resend email settings are incomplete", retryable=False)

    payload = json.dumps({
        "from": settings.EMAIL_FROM,
        "to": [recipient],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }).encode()
    request = Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.RESEND_API_KEY}",
            "Content-Type": "application/json",
            "Idempotency-Key": dedupe_key,
            "User-Agent": "SmartLibraryPlatform/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read())
    except HTTPError as error:
        retryable = error.code in {408, 409, 425, 429} or error.code >= 500
        raise EmailProviderError(
            _resend_http_error_message(error), retryable=retryable
        ) from error
    except (TimeoutError, URLError, OSError) as error:
        raise EmailProviderError(f"Resend request failed: {error}", retryable=True) from error
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as error:
        logger.exception("Resend returned an unreadable response")
        raise EmailProviderError(
            "Resend returned an unreadable response", retryable=True
        ) from error

    message_id = result.get("id") if isinstance(result, dict) else None
    if not isinstance(message_id, str) or not message_id:
        raise EmailProviderError("Resend response did not include an email id", retryable=True)
    return message_id
