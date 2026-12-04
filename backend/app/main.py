"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.database import engine
from app.core.logging import setup_logging
from app.core.request_timing import RequestTimingMiddleware
from app.search.provider import get_embedding_provider
from app.services.razorpay_client import razorpay_mode

logger = logging.getLogger(__name__)


def _prewarm_embedding_model() -> None:
    """Load the search model off the startup path; search can retry failures later."""
    try:
        get_embedding_provider().embed_texts(["library book"])
    except Exception:  # noqa: BLE001 - startup and keyword fallback must remain available
        logger.warning("Embedding model prewarm failed; search will retry on demand", exc_info=True)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage application startup and shutdown lifecycle."""
    setup_logging()
    worker_stop = Event()
    workers: list[Thread] = []
    if settings.SEMANTIC_SEARCH_ENABLED and settings.SEMANTIC_SEARCH_PREWARM_ENABLED:
        Thread(target=_prewarm_embedding_model, name="embedding-prewarm", daemon=True).start()
    if getattr(settings, "EMAIL_PROVIDER", "off") == "resend":
        from app.workers.email_worker import run as run_email_worker

        workers.append(Thread(
            target=run_email_worker,
            kwargs={"stop_event": worker_stop},
            name="email-outbox-worker",
            daemon=True,
        ))
    if getattr(settings, "RAZORPAY_RECONCILIATION_ENABLED", False) and razorpay_mode() != "off":
        from app.workers.payment_reconciliation import run as run_payment_reconciliation

        workers.append(Thread(
            target=run_payment_reconciliation,
            kwargs={"stop_event": worker_stop},
            name="payment-reconciliation-worker",
            daemon=True,
        ))
    for worker in workers:
        worker.start()
    try:
        yield
    finally:
        worker_stop.set()
        for worker in workers:
            worker.join(timeout=20)
        engine.dispose()


app = FastAPI(
    title="Smart Library Platform API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(RequestTimingMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Server-Timing"],
)

app.include_router(api_router, prefix="/api/v1")
