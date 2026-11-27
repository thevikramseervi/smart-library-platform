"""Server-side requests to Razorpay for hosted fine checkout."""

import base64
import json
import logging
from urllib.error import URLError
from urllib.request import Request, urlopen

from fastapi import HTTPException

from app.core.config import settings

logger = logging.getLogger(__name__)


def razorpay_mode() -> str:
    """Only expose checkout when all credentials match the configured mode."""
    mode = settings.RAZORPAY_MODE
    if (
        mode != "off"
        and settings.RAZORPAY_KEY_ID.startswith(f"rzp_{mode}_")
        and settings.RAZORPAY_KEY_SECRET
        and settings.RAZORPAY_WEBHOOK_SECRET
    ):
        return mode
    return "off"


def razorpay_request(method: str, path: str, payload: dict | None = None) -> dict:
    """Call a fixed provider host without exposing credentials or errors to clients."""
    credentials = f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}".encode()
    authorization = base64.b64encode(credentials).decode("ascii")
    request = Request(
        f"https://api.razorpay.com/v1/{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Basic {authorization}", "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urlopen(request, timeout=8) as response:
            result = json.load(response)
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        logger.warning("Razorpay checkout API request failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="The payment provider could not complete the request. Try again.",
        ) from exc
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="Unexpected payment provider response.")
    return result
