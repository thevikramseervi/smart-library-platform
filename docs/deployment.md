# Deployment Guide

Production deployment guidance for the current Smart Library Platform implementation.

This document covers a typical stack:

- **Frontend:** Vercel  
- **Backend:** Render, Railway, Fly.io, or similar  
- **Database:** Neon PostgreSQL  

Adjust host-specific steps for your provider.

---

## Overview

```text
Vercel (React static/Vite)
        ↓ HTTPS
Render / Railway / Fly (FastAPI + Uvicorn)
        ↓ TLS
Neon PostgreSQL
```

---

## Database (Neon)

### 1. Create production database

1. Create a Neon project for production (separate from development).
2. Copy the connection string.
3. Ensure the URL uses SSL:

   ```text
   postgresql+psycopg://user:password@ep-xxx.region.aws.neon.tech/dbname?sslmode=require
   ```

### 2. Run migrations

From your deployment pipeline or locally against the production URL:

```bash
cd backend
export DATABASE_URL="postgresql+psycopg://..."
uv sync
uv run alembic upgrade head
```

**Do not** run autogenerate migrations in production without review.

### Merge catalog records with equivalent ISBNs

Apply `032_book_merge_redirects` and deploy the updated backend and frontend
before merging. This lets existing book detail and edit URLs resolve to the
surviving book. Run the preview against the database you intend to change.

```bash
cd backend
uv run python -m app.scripts.merge_isbn_duplicates
```

Review the listed books and resolve any blockers. Keep a restorable database
snapshot before applying. For example, if the reviewed preview reports 45
duplicate records, run the following command.

```bash
uv run python -m app.scripts.merge_isbn_duplicates --apply --expect-merges 45
```

The command updates the catalog in one transaction and writes the merge to the
audit log. Copy IDs, QR codes, loans, reservations, and reviews are retained.
Previously archived books and their copies keep their original records.
Any ISBN-only updates and merged books whose search text changed can be
reindexed through the admin Search Index page. Run the preview again to confirm
there are no remaining merges or ISBN updates.

### 3. Seed strategy

| Environment | Recommendation |
|-------------|----------------|
| Local / staging | Run `SEED_ALLOWED=true uv run python -m app.db.seed` |
| Production | **Do not** run the dev seed script |

For production, create the initial admin account via:

- A one-off secure script, or
- Temporary seed with passwords rotated immediately, or
- Direct database insert with bcrypt hash

The dev seed uses known passwords (`admin123456`, etc.) and must not be used in production.

---

## Backend Deployment

Compatible with any platform that runs a Python web service, or via the
provided Docker image.

### Docker (backend/Dockerfile)

```bash
cd backend
docker build -t smart-library-backend .
docker run -p 8000:8000 \
  -e DATABASE_URL='postgresql+psycopg://...' \
  -e JWT_SECRET_KEY='...' \
  smart-library-backend
```

The image runs Uvicorn as a non-root user and includes a healthcheck on
`/api/v1/health`. Run `alembic upgrade head` as a separate release step
against the same image.

### Build & start (generic)

```bash
cd backend
uv sync --frozen
uv run alembic upgrade head   # in release phase or CI
uv run uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

### Render example

1. Create a **Web Service** connected to the repository.
2. Root directory: `backend`
3. Build command: `uv sync --frozen`
4. Start command: `uv run uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Add environment variables (see below).
6. Apply the [database migrations](#2-run-migrations) to the Neon database used by this service before deploying code that depends on them.
7. For transactional email, configure the email environment variables on this
   Web Service. When `EMAIL_PROVIDER=resend`, the backend starts its email-outbox
   worker as a background thread, so a separate Render Background Worker is not
   required. The database outbox preserves queued messages across restarts; on a
   free web service, email delivery pauses while Render has spun the service down.

### Railway / Fly.io

Same pattern: install with `uv sync`, migrate on deploy, start Uvicorn on `$PORT`.

---

## Frontend Deployment (Vercel)

1. Import the repository in Vercel.
2. Set **Root Directory** to `frontend`.
3. Build settings (defaults usually work):

   | Setting | Value |
   |---------|-------|
   | Install | `pnpm install` |
   | Build | `pnpm build` |
   | Output | `dist` |

4. Set environment variable:

   ```text
   VITE_API_BASE_URL=https://your-api.example.com/api/v1
   ```

5. Deploy. Vercel serves the Vite production build.

> Environment variables prefixed with `VITE_` are embedded at **build time**. Redeploy after changing the API URL.

---

## Environment Variables

### Backend (required)

| Variable | Description | Example |
|----------|-------------|---------|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+psycopg://...@neon.tech/db?sslmode=require` |
| `JWT_SECRET_KEY` | Secret for signing JWTs — must be ≥ 32 chars and not a known default; startup fails otherwise | Strong random string (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `CORS_ORIGINS` | JSON array of allowed frontend origins | `["https://app.example.com"]` |

### Backend (optional)

| Variable | Default | Description |
|----------|---------|-------------|
| `JWT_ALGORITHM` | `HS256` | JWT algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Token lifetime |
| `ALLOW_INSECURE_SECRETS` | `false` | Escape hatch permitting weak JWT secrets (local dev/testing only) |
| `LOAN_PERIOD_DAYS` | `14` | Loan duration fallback when no active database circulation policy exists |
| `RESERVATION_EXPIRY_DAYS` | `7` | Reservation expiry fallback when no active database circulation policy exists |
| `DAILY_OVERDUE_FINE_RATE` | `10.00` | Fine rate fallback in INR per calendar day when no active database circulation policy exists |
| `MAX_FINE_AMOUNT` | `500.00` | Per-fine cap fallback when no active database circulation policy exists |
| `MAX_ACTIVE_LOANS` | `5` | Concurrent loan limit fallback when no active database circulation policy exists |
| `LOGIN_RATE_LIMIT_ATTEMPTS` | `5` | Failed logins before lockout |
| `LOGIN_RATE_LIMIT_WINDOW_SECONDS` | `300` | Lockout window |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | FastEmbed model for semantic search |
| `SEMANTIC_SEARCH_ENABLED` | `true` | Master switch for vector queries |
| `SEMANTIC_SEARCH_PREWARM_ENABLED` | `true` | Preload the embedding model in a background thread after startup; set `false` to load on the first semantic query instead |
| `DEV_ADMIN_*` | see `.env.example` | Dev seed overrides (local only) |
| `DEV_LIBRARIAN_*` | see `config.py` defaults | Dev seed overrides (local only) |
| `CLOUD_STORAGE_BUCKET` | empty | R2 bucket name; required for digital PDF operations |
| `CLOUD_STORAGE_KEY` | empty | R2 access key ID |
| `CLOUD_STORAGE_SECRET` | empty | R2 secret access key |
| `CLOUD_STORAGE_ENDPOINT` | empty | Account-specific R2 S3 endpoint, e.g. `https://<account-id>.r2.cloudflarestorage.com` |

### Frontend (required)

| Variable | Description | Example |
|----------|-------------|---------|
| `VITE_API_BASE_URL` | Backend API base URL | `https://api.example.com/api/v1` |

---

## Post-Deploy Checklist

- [ ] `DATABASE_URL` set with `sslmode=require` (Neon)
- [ ] `uv run alembic upgrade head` succeeded (use `alembic heads` to verify the checked-out revision)
- [ ] `JWT_SECRET_KEY` is a strong unique value — the server **refuses to start** on known defaults or secrets under 32 characters
- [ ] `CORS_ORIGINS` includes the exact Vercel frontend URL (scheme + host, no trailing slash)
- [ ] `VITE_API_BASE_URL` points to the deployed backend `/api/v1`
- [ ] Frontend redeployed after setting `VITE_API_BASE_URL`
- [ ] Dev seed never run against production (`SEED_ALLOWED=true` is required even to attempt it)
- [ ] `GET /api/v1/health` returns `{ "status": "ok", "database": "connected" }`
- [ ] If semantic search is enabled, embeddings built after deploy: `uv run python -m app.scripts.reindex_embeddings` (downloads the ONNX model on first run)
- [ ] Production admin account created (not dev seed passwords)
- [ ] Dev seed **not** run on production (or passwords rotated immediately)

---

## CORS Configuration

Backend reads `CORS_ORIGINS` as a JSON array:

```text
CORS_ORIGINS=["https://your-app.vercel.app"]
```

For multiple origins (preview + production):

```text
CORS_ORIGINS=["https://your-app.vercel.app","https://preview.vercel.app"]
```

Restart/redeploy the backend after changes.

---

## Health Monitoring

Use for uptime checks and load balancer health probes:

```http
GET /api/v1/health
```

Returns `200` with `status: ok` when the database is reachable; `503` when degraded.

---

## Security Notes

- Never commit `.env` files.
- Rotate `JWT_SECRET_KEY` if compromised (invalidates all tokens).
- Use HTTPS everywhere in production.
- Restrict admin account creation in production.
- Keep Neon credentials in platform secret stores (Render env, Vercel env, etc.).
- Login lockout state is held in process memory. With multiple API workers or replicas, workers do not share lockout counters; restarting a worker clears its counters.

---

## Optional Online Fine Payments

Apply all migrations through the current repository head
to the database the deployed backend uses. A Render backend connected to Neon
uses that Neon database.
Checkout is off by default (`RAZORPAY_MODE=off`).

### Test setup

For the demo, use a dedicated demo database and set these values on the backend:

```ini
RAZORPAY_MODE=test
RAZORPAY_KEY_ID=rzp_test_...
RAZORPAY_KEY_SECRET=...
RAZORPAY_WEBHOOK_SECRET=...
RAZORPAY_RETURN_URL=https://your-demo-frontend.example/circulation/my-fines
```

### Webhook setup

In Razorpay, select the mode that matches the backend configuration and
register `https://<backend-host>/api/v1/fines/payments/webhook`. Use the public
backend origin (for example, the Render service URL). Generate a separate
webhook secret with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`
and enter the same value in Razorpay's **Secret** field and the backend's
`RAZORPAY_WEBHOOK_SECRET` setting. Select `payment_link.paid`,
`payment_link.cancelled`, and `payment_link.expired`.

For local development, the app also checks checkout status when students
return to **My Fines**. This can verify the return flow without a public webhook.
Open a Standard Payment Link in Test Mode to see which payment options your
account offers. The app requests UPI, cards, and net banking. Availability and
fees depend on the Razorpay account and payment method. Use Test Mode for
simulated payments.

### Live setup

1. Use the approved merchant account for collecting library fines. Submit the
   public frontend URL for website verification if Razorpay requests it. If
   reviewer access is required, provide a dedicated demo student account.
2. In the backend environment on Render, set `RAZORPAY_MODE=live` and configure
   the live credentials in `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`. Set
   `RAZORPAY_RETURN_URL` to the deployed
   frontend's `/circulation/my-fines` page.
3. Configure the webhook in Live Mode using a live webhook secret. Save the
   matching secret in the backend environment and redeploy.
4. In **My Fines → Outstanding**, confirm an eligible finalized charge can open
   checkout. Verify that a captured payment appears in Razorpay and the selected
   charges move to **Paid** in the app. Check the webhook delivery in Razorpay.

Store the API and webhook secrets in the backend environment. Keep the demo
deployment on its own database and test credentials.

Recheck pending checkouts in **Circulation → Fines → Online payments** before
changing modes. Open checkouts keep their charges reserved until the original
mode confirms payment, cancellation, or expiry. Test receipts are labeled as
simulated, and circulation reports exclude them from revenue totals.

### Automatic reconciliation

Apply migration `033_payment_reconciliation` before deploying the updated backend.
The backend starts a reconciliation worker when Razorpay is configured. It runs
inside the existing API service and works independently of the email worker.
Set `RAZORPAY_RECONCILIATION_ENABLED=false` to pause automatic checks while keeping
webhooks, checkout status checks, and staff rechecks available.

The worker checks due checkouts on startup and waits up to ten minutes between
passes when idle. It schedules retries two minutes apart before expiry and ten
minutes apart after expiry, until 24 hours after expiry. The backend must be
running for background checks to occur. A provider-confirmed capture updates
the selected charges, notifications, and audit log. A verified cancellation or
expiry releases the charges. Checkouts that remain unresolved or conflict with
local charge records appear under **Needs attention** for staff review.

## Configuration Notes for Implemented and Future Features

Features may require additional configuration:

| Feature | Additional config |
|---------|-------------------|
| Digital PDFs | Configure all four `CLOUD_STORAGE_*` values for a private Cloudflare R2 bucket |
| Semantic search | Already implemented. PostgreSQL must support pgvector; build embeddings with the reindex command. Keyword search is used if no index is available or semantic inference fails. |

In-app notifications use the application database and need no external service.
Transactional email uses a database outbox and the Resend API. It is disabled
until configured. Verify a sending domain with Resend, then set these values on
the Render Web Service:

| Variable | Value |
|---------|-------|
| `EMAIL_PROVIDER` | `resend` |
| `RESEND_API_KEY` | Private Resend API key; backend only |
| `EMAIL_FROM` | Sender such as `Smart Library <notices@your-verified-domain>` |
| `EMAIL_FRONTEND_URL` | Public frontend origin, e.g. `https://library.vikramseervi.com` |
| `EMAIL_WORKER_POLL_SECONDS` | Optional; defaults to `15` |
| `EMAIL_WORKER_MAX_ATTEMPTS` | Optional; defaults to `8` |

Apply Alembic head before setting `EMAIL_PROVIDER=resend`. The backend starts
the worker automatically when Resend is configured. It sends transactional
messages for circulation and fine notifications, and schedules due/overdue
reminders. It retries temporary failures and uses a stable provider idempotency
key. Failed jobs remain in the database for diagnosis; credentials are never
stored in email rows or exposed to the frontend. For local development, the API
also starts the worker when these values are set. Never put the Resend key in
frontend environment variables.

Recipients must have real, deliverable email addresses. Seed/demo addresses such
as `student@library.local` are placeholders and cannot receive email; use an
account with an address you control when verifying delivery.

See [`architecture.md`](architecture.md) for the current module overview and
remaining planned modules.

With semantic search enabled, model prewarming is on by default. The first
model initialization can use CPU and memory and may download model files if
they are not already cached. Prewarming runs in the background and a failure
does not block application startup; set `SEMANTIC_SEARCH_PREWARM_ENABLED=false`
to defer initialization until a semantic query arrives.

---

## Related Documentation

- [`setup.md`](setup.md) — local development
- [`api-spec.md`](api-spec.md) — API reference
- [`../backend/README.md`](../backend/README.md) — backend commands
