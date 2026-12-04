# Smart Library Platform - Database Design

**Implementation snapshot:** 2026-12-04 (Alembic head `033_payment_reconciliation`)

## Overview

The Smart Library Platform uses **PostgreSQL** managed by **Alembic migrations** in `backend/alembic/versions/`.

This document has two parts:

1. **[Implemented Schema](#implemented-schema)** — tables that exist in migrations today  
2. **[Planned Schema](#planned-schema-not-yet-implemented)** — future tables documented for design reference only  

Do not assume planned tables exist in the database until a migration adds them.

---

# Database Standards

## Primary Keys

Entity tables use UUID primary keys. The many-to-many junction tables
`book_authors` and `book_categories` use composite foreign-key primary keys.

## Timestamps

Most entities contain:

```sql
created_at TIMESTAMP WITH TIME ZONE
updated_at TIMESTAMP WITH TIME ZONE
```

## Soft Deletes

Major business entities use:

```sql
deleted_at TIMESTAMP WITH TIME ZONE NULL
```

Applied to: `users`, `books`, `authors`, `categories`, `publishers` (when deleted via API).

---

# Implemented Schema

Tables and changes created by Alembic migrations `001` through `033`.

## Migration History

| Revision | Tables / changes |
|----------|------------------|
| `001_core_schema` | `roles`, `departments`, `users`; enables `pgcrypto` |
| `002_catalog_schema` | `publishers`, `languages`, `authors`, `categories`, `books`, `book_authors`, `book_categories`, `book_copies` |
| `003_circulation_schema` | `transactions`, `reservations`, `fines` |
| `004_book_copy_retired_status` | Adds `RETIRED` to `BookCopyStatus` enum |
| `005_enable_pgvector` | Enables PostgreSQL `vector` extension |
| `006_search_schema` | `book_embeddings`, `books.search_vector`, FTS/trigram/HNSW indexes; enables `pg_trgm` |
| `007_missing_fk_indexes` | Indexes `book_copies.book_id`, `reservations(student_id, status)`; UNIQUE index on `fines.transaction_id`; model metadata mirrors DB constraints |
| `008_transaction_reservation_link` | `transactions.reservation_id` FK + index (which queued reservation an issue fulfilled) |
| `009_user_token_version` | `users.token_version` for JWT session revocation on password reset/change |
| `010_transaction_returned_by` | `transactions.returned_by` FK recording which staff member processed a return |
| `011_embedding_384_dims` | Resizes `book_embeddings.embedding` to `vector(384)` for FastEmbed's bge-small-en-v1.5; invalidates prior-model vectors |
| `012_ratings` | `ratings`: one 1-5 score per student per book (UNIQUE + CHECK constraints, ON DELETE CASCADE) |
| `013_circulation_policies` | `circulation_policies`: database-backed active circulation rules and administrator attribution |
| `014_model_index_alignment` | Adds model-declared copy-status and rating lookup indexes; removes the redundant unique index on `fines.transaction_id` (the unique constraint from `003` remains) |
| `015_book_renewals` | Adds `transactions.renewal_count` and `circulation_policies.max_renewals` (default one renewal per loan) |
| `016_in_app_notifications` | Adds persistent, user-scoped notifications and unread/read tracking |
| `017_book_issued_type` | Allows `BOOK_ISSUED` notification records |
| `018_loan_overdue_type` | Allows `LOAN_OVERDUE` notification records |
| `019_return_and_fine_paid_types` | Allows `BOOK_RETURNED` and `FINE_PAID` notification records |
| `020_audit_logs` | Adds append-only `audit_logs` for catalog, reference-data, department, user, circulation, and policy actions |
| `021_rating_reviews` | Adds optional written review text to each student's existing rating |
| `022_digital_resources` | Adds metadata for one private R2 PDF per catalog book |
| `023_student_admission_year` | Replaces `users.semester` with optional `users.admission_year`; existing semester values are not reinterpreted |
| `024_recommendation_feedback` | Adds persistent per-student, per-book recommendation feedback (`LIKE` or `DISMISS`) |
| `025_revoked_tokens` | Stores logged-out token digests and their expiration times |
| `026_lost_loans` | Adds lost-loan status and dates, replacement charges, and loss notifications |
| `027_fine_payments` | Adds online checkout attempts and their selected fines |
| `028_fine_payment_method` | Records online and desk payment channels |
| `029_cash_payment_method` | Allows verified UPI and staff-recorded cash payment methods |
| `030_online_payment_methods` | Adds verified card and net banking methods |
| `031_email_outbox` | Adds the durable, idempotent transactional email queue |
| `032_book_merge_redirects` | Adds references from archived duplicates to surviving records and enforces ISBN uniqueness among active books |
| `033_payment_reconciliation` | Schedules background rechecks for pending Razorpay checkouts |

Migration `014` aligns the copy and rating indexes with SQLAlchemy metadata.
Migration `014` removed the duplicate fines index introduced in `007`. Migration `026` replaces the original fine uniqueness constraint with uniqueness on `(transaction_id, kind)`.
This section describes the schema produced by migrations rather than an
autogenerated schema comparison.

---

## Role and Status Values (Implemented)

### Role names (stored in `roles.name`; not a PostgreSQL enum)

```text
ADMIN
LIBRARIAN
STUDENT
```

### BookCopyStatus

```text
AVAILABLE
BORROWED
RESERVED
LOST
DAMAGED
RETIRED
```

`LOST`, `DAMAGED`, and `RETIRED` copies are excluded from `available_copies` and cannot be issued. Staff update copy status via `PUT /book-copies/{id}` when the copy is not on loan. `BORROWED` and `RESERVED` are managed by circulation workflows.

### TransactionStatus

```text
ISSUED
RETURNED
LOST
```

**Overdue is not stored.** A loan is overdue when `status = ISSUED` AND `due_at < current_date`. API responses include computed `is_overdue`.

> The enum value `OVERDUE` is **not used** in the current schema.

### ReservationStatus

```text
ACTIVE
FULFILLED
CANCELLED
EXPIRED
```

### EmbeddingStatus

```text
PENDING
INDEXED
FAILED
```

Used by `book_embeddings.embedding_status`. Only rows with `INDEXED` and a non-null embedding participate in semantic search.

Book create/update requests mark the row `PENDING` and schedule a targeted
background embedding update using FastEmbed with `BAAI/bge-small-en-v1.5`.
Renaming a linked author, category, or publisher also marks each affected book
pending and schedules reindexing. The admin status view compares content hashes
so stale vectors count as pending. If indexing fails or is interrupted, the row
remains `FAILED`/`PENDING` and can be retried or rebuilt with
`uv run python -m app.scripts.reindex_embeddings`.

---

## roles

| Column     | Type        | Constraints     |
| ---------- | ----------- | --------------- |
| id         | UUID        | PK              |
| name       | VARCHAR(50) | UNIQUE NOT NULL |
| created_at | TIMESTAMPTZ | NOT NULL        |
| updated_at | TIMESTAMPTZ | NOT NULL        |

## departments

| Column      | Type         |
| ----------- | ------------ |
| id          | UUID         |
| name        | VARCHAR(100) |
| code        | VARCHAR(20)  |
| description | TEXT         |
| created_at  | TIMESTAMPTZ  |
| updated_at  | TIMESTAMPTZ  |

`code` is UNIQUE. Hard delete via API only when no active users reference the department.

## users

| Column        | Type         |
| ------------- | ------------ |
| id            | UUID         |
| role_id       | UUID         |
| department_id | UUID         |
| first_name    | VARCHAR(100) |
| last_name     | VARCHAR(100) |
| email         | VARCHAR(255) |
| phone         | VARCHAR(20)  |
| student_code  | VARCHAR(100) |
| password_hash | TEXT         |
| admission_year| INTEGER      |
| is_active     | BOOLEAN      |
| token_version | INTEGER      |
| created_at    | TIMESTAMPTZ  |
| updated_at    | TIMESTAMPTZ  |
| deleted_at    | TIMESTAMPTZ  |

Constraints: `email` UNIQUE, `student_code` UNIQUE. Default `token_version = 0`.

Students require a `department_id`; `admission_year` is optional and does not advance automatically. Admins and librarians must have NULL `admission_year`.

JWTs carry the `token_version` value at issue time; resetting or changing a password increments the column, invalidating all previously issued tokens for that user.

## publishers, languages, authors, categories

Catalog reference tables: publishers (`name`, website, country), languages
(`name`, `code`), authors (`name`, bio), and categories (`name`, description).
Publishers, authors, and categories are soft-deleted; languages have no delete
endpoint. Publisher, language, and category names are unique; language codes
are unique. Author names are not unique.

## books

Core bibliographic record. `is_digital` indicates that a digital resource is
attached to the book; upload/removal endpoints keep this flag in sync.

| Column | Type | Constraints / notes |
| ------ | ---- | --------------------- |
| id | UUID | PK |
| title | VARCHAR(500) | NOT NULL |
| isbn | VARCHAR(50) | Nullable, unique among active books. Valid new ISBNs are stored as ISBN-13. |
| merged_into_id | UUID | Nullable self-reference. Only archived duplicates can point to another book. |
| publisher_id | UUID | FK → `publishers.id`, NOT NULL |
| language_id | UUID | FK → `languages.id`, NOT NULL |
| edition | VARCHAR(50) | Nullable |
| publication_year | INTEGER | Nullable |
| description | TEXT | Nullable |
| cover_image_url | TEXT | Nullable |
| is_digital | BOOLEAN | NOT NULL, default false |
| search_vector | TSVECTOR | Nullable legacy column; current search does not populate or query it |
| created_at / updated_at / deleted_at | TIMESTAMPTZ | Standard timestamps and soft delete |

GIN index `ix_books_search_vector` (partial: `deleted_at IS NULL`). Trigram index `ix_books_title_trgm` for autocomplete.

## book_embeddings

1:1 semantic search metadata per book. Canonical embed text is rebuilt from catalog metadata at index time (not stored).

| Column | Type | Notes |
| ------ | ---- | ----- |
| book_id | UUID | PK, FK → `books.id` ON DELETE CASCADE |
| embedding | vector(384) | NULL while `PENDING`, `FAILED`, or not yet indexed |
| embedding_status | EmbeddingStatus | Default `PENDING` |
| content_hash | CHAR(64) | SHA-256 of canonical text |
| model_name | VARCHAR(100) | Set on successful index |
| model_version | VARCHAR(50) | Stored field; current reindexing writes an empty string |
| last_error | TEXT | Populated when `FAILED` |
| indexed_at | TIMESTAMPTZ | Set when status → `INDEXED` |
| created_at / updated_at | TIMESTAMPTZ | Standard |

## digital_resources

At most one private PDF resource per catalog book. File bytes are stored in
Cloudflare R2; PostgreSQL stores only metadata and an opaque object key.

| Column | Type | Constraints / notes |
| ------ | ---- | ------------------- |
| id | UUID | PK |
| book_id | UUID | FK → `books.id` ON DELETE CASCADE, UNIQUE |
| storage_key | VARCHAR(500) | UNIQUE opaque R2 object key |
| original_filename | VARCHAR(255) | Display/download filename |
| file_size | BIGINT | Positive; upload limit is 25 MB |
| uploaded_by | UUID | Nullable FK → `users.id` ON DELETE SET NULL |
| created_at / updated_at | TIMESTAMPTZ | Standard |

Indexes: HNSW on `embedding` (`vector_cosine_ops`), partial btree `ix_book_embeddings_indexed` for indexed rows.

## book_authors, book_categories

Many-to-many junction tables.

## book_copies

| Column         | Type           |
| -------------- | -------------- |
| id             | UUID           |
| book_id        | UUID           |
| inventory_code | VARCHAR(100)   |
| qr_code_value  | VARCHAR(100)   |
| location       | VARCHAR(100)   |
| status         | BookCopyStatus |
| acquired_date  | DATE           |
| created_at     | TIMESTAMPTZ    |
| updated_at     | TIMESTAMPTZ    |

`inventory_code` and `qr_code_value` are both UNIQUE. The service defaults
`qr_code_value` to `inventory_code`; the frontend uses it to generate printable copy labels and decode staff issue/return scans.

## transactions

| Column         | Type              |
| -------------- | ----------------- |
| id             | UUID              |
| book_copy_id   | UUID              |
| student_id     | UUID              |
| issued_by      | UUID              |
| returned_by    | UUID (nullable)   |
| reservation_id | UUID (nullable)   |
| issued_at      | TIMESTAMPTZ       |
| due_at         | DATE              |
| renewal_count  | INTEGER (>= 0)    |
| returned_at    | TIMESTAMPTZ (nullable) |
| lost_at        | TIMESTAMPTZ (nullable) |
| loss_reported_on | DATE (nullable) |
| status         | TransactionStatus |
| created_at     | TIMESTAMPTZ       |
| updated_at     | TIMESTAMPTZ       |

Indexes: `(student_id, status)`, `status`, `due_at`, `reservation_id`; partial unique index enforcing one open loan per copy (`status = ISSUED`).

Business rules:

* Issue only when copy status is `AVAILABLE` (or `RESERVED` for the head of the book's queue)
* Declaring a loan lost closes it as `LOST` and marks the physical copy `LOST`
* Return sets transaction `RETURNED` and copy `AVAILABLE`, or copy `RESERVED` when an active queue remains
* `due_at` = issue date + the active policy's `loan_period_days` (default 14); runtime settings are used only when no active policy exists
* Students with unpaid fines cannot borrow (HTTP 409)
* Students cannot exceed the active policy's `max_active_loans` concurrent-loan limit (default 5)
* Students can renew their own active, non-overdue loan when no active reservation queue exists for the book and they have no unpaid fines; each renewal extends the current due date by the active policy's loan period
* Each loan can be renewed up to the active policy's `max_renewals` (default 1; 0 disables renewals); the renewal count is stored on the transaction
* Issue/return serialize on row locks: the student and copy rows are locked `FOR UPDATE` before status checks

## reservations

| Column           | Type              |
| ---------------- | ----------------- |
| id               | UUID              |
| student_id       | UUID              |
| book_id          | UUID              |
| reservation_date | TIMESTAMPTZ       |
| expiry_date      | TIMESTAMPTZ       |
| status           | ReservationStatus |
| created_at       | TIMESTAMPTZ       |
| updated_at       | TIMESTAMPTZ       |

Indexes: `(book_id, status, reservation_date)`, `(student_id, status)`; partial UNIQUE `(student_id, book_id) WHERE status = 'ACTIVE'`.

Business rules:

* Allowed only when no `AVAILABLE` copies exist for the book
* FIFO queue by `reservation_date`; position computed at query time
* One active reservation per student per book (DB-enforced by the partial unique index)
* Cancelling or expiring the last active reservation releases copies held as `RESERVED` back to `AVAILABLE`

## fines

| Column         | Type          |
| -------------- | ------------- |
| id             | UUID          |
| transaction_id | UUID          |
| kind           | VARCHAR(16)   |
| amount         | DECIMAL(10,2) |
| reason         | VARCHAR       |
| paid           | BOOLEAN       |
| paid_at        | TIMESTAMPTZ   |
| payment_method | VARCHAR(16), nullable |
| created_at     | TIMESTAMPTZ   |
| updated_at     | TIMESTAMPTZ   |

The unique key is `(transaction_id, kind)`. The supported kinds are `OVERDUE` (default) and `REPLACEMENT`. Migration `026` classifies existing fines as `OVERDUE`.

Business rules:

* Accrues on overdue open loans when fine lists, dashboards, or borrowing eligibility are read: `(today - due_at)` **calendar days** × the active policy's `daily_overdue_fine_rate` (default ₹10.00/day), clamped to its `max_fine_amount` (default ₹500.00); runtime settings are used only when no active policy exists
* The overdue charge is finalized using the return date or the recorded loss report date
* A lost loan may also have a separate replacement charge. A replacement amount of zero creates no charge
* Unpaid fines block new issues
* Staff can record payment for finalized fines when no online checkout holds the charge. A conditional update prevents duplicate staff payments.

## fine_payments and fine_payment_items

Migration `027_fine_payments` adds both tables.

- `fine_payments` stores the student, total in paise, mode (`test` or `live`), status (`pending`, `paid`, `cancelled`, or `expired`), provider link and payment IDs, checkout URL, and timestamps. A partial unique index allows at most one pending checkout per student.
- Migration `033_payment_reconciliation` adds `next_recheck_at` and a partial index for due checks by mode. A pending checkout with a null schedule requires staff attention. Existing pending checkouts are due for an initial recheck after the migration.
- `fine_payment_items` stores each selected fine and its amount in paise. The primary key is `(payment_id, fine_id)`. A confirmed checkout marks its selected fines paid together.
- Fine records store `UPI`, `CARD`, or `NETBANKING` when Razorpay confirms the method, `ONLINE` for other or unverified online methods, `CASH` for cash recorded by staff, or `DESK` for other desk payments. Historical confirmed online checkouts are backfilled as `ONLINE`; other older payments retain a null method.

## circulation_policies

Added in migration `013_circulation_policies`; renewal limit added in migration `015_book_renewals`.

| Column                  | Type          |
| ----------------------- | ------------- |
| id                      | UUID          |
| name                    | VARCHAR(100)  |
| daily_overdue_fine_rate | DECIMAL(10,2) |
| max_fine_amount         | DECIMAL(10,2) |
| loan_period_days        | INTEGER       |
| max_active_loans        | INTEGER       |
| max_renewals            | INTEGER       |
| reservation_expiry_days | INTEGER       |
| is_active               | BOOLEAN       |
| updated_by              | UUID (FK → users, SET NULL) |
| created_at              | TIMESTAMPTZ   |
| updated_at              | TIMESTAMPTZ   |

Constraints: Check constraints on non-negative fine rates, positive loan periods and loan limits, and a renewal limit from 0 through 5.

## notifications

Added in migration `016_in_app_notifications`. Each notification belongs to one
user and has a unique event key per user so repeated reads or concurrent event
processing do not create duplicates.

| Column            | Type          | Notes |
|-------------------|---------------|-------|
| id                | UUID          | Primary key |
| user_id           | UUID          | FK to `users.id`, cascades on user deletion |
| event_key         | VARCHAR(200)  | Unique with `user_id`; idempotency key |
| notification_type | VARCHAR(40)   | `BOOK_ISSUED`, `BOOK_RETURNED`, `BOOK_DECLARED_LOST`, `RESERVATION_READY`, `DUE_SOON`, `LOAN_OVERDUE`, `FINE_RECORDED`, or `FINE_PAID` |
| title             | VARCHAR(120)  | Short heading |
| message           | TEXT          | User-facing detail |
| link              | VARCHAR(255)  | Optional internal frontend path |
| read_at           | TIMESTAMPTZ   | NULL until read |
| created_at        | TIMESTAMPTZ   | Creation time |
| updated_at        | TIMESTAMPTZ   | Updated time |

Indexes: `(user_id, created_at)`, `(user_id, read_at)`; UNIQUE `(user_id, event_key)`.
Due-soon reminders are created on authenticated notification-center reads for
student loans due today through three days ahead. Overdue alerts are created
once per overdue loan on the same app-driven check. When transactional email is
enabled, the email worker also performs a daily reminder sweep for all students.

## email_outbox

Added in migration `031_email_outbox`. Email jobs are inserted in the same
database transaction as their corresponding in-app notification, so a failed
business transaction cannot send an email without recording the event. The
Resend provider is optional; when enabled, the API process starts a worker
thread that claims and delivers queued messages.

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| dedupe_key | VARCHAR(64) | UNIQUE idempotency key for a user/event |
| recipient | VARCHAR(255) | Destination address |
| subject | VARCHAR(255) | Email subject |
| html_body / text_body | TEXT | HTML and plain-text versions |
| status | VARCHAR(20) | `PENDING`, `SENDING`, `SENT`, or `FAILED` |
| attempt_count | INTEGER | Delivery attempts |
| available_at | TIMESTAMPTZ | Earliest retry/delivery time |
| locked_until | TIMESTAMPTZ, nullable | Lease expiry for a claimed job |
| sent_at | TIMESTAMPTZ, nullable | Successful delivery time |
| provider_message_id | VARCHAR(255), nullable | Resend message ID |
| last_error | TEXT, nullable | Most recent delivery error |
| metadata | JSONB | Event type and small delivery context |
| created_at / updated_at | TIMESTAMPTZ | Standard timestamps |

Indexes: UNIQUE `dedupe_key`; check constraint on `status`; delivery index on
`(status, available_at, created_at)`. Temporary provider errors are retried
with increasing delays; permanent errors or exhausted retries are marked
`FAILED` for diagnosis.

## audit_logs

Added in migration `020_audit_logs`. Events are created in the same transaction
as the successful action. The API exposes read-only, admin-only listing; older
actions are not backfilled.

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | Primary key |
| actor_user_id | UUID nullable | FK to `users.id`, set null on physical deletion |
| actor_name | VARCHAR(201) | Actor name snapshot retained independently of the user row |
| actor_email | VARCHAR(255) | Actor email snapshot retained independently of the user row |
| action | VARCHAR(40) | Book/copy changes, user administration, circulation, reservations, fines, or policy action (see the API specification for values) |
| entity_type | VARCHAR(40) | Related entity family, such as `TRANSACTION`, `FINE`, or `CIRCULATION_POLICY` |
| entity_id | VARCHAR(100) | Related entity identifier |
| summary | VARCHAR(500) | Human-readable action description |
| details | JSONB | Structured action-specific context; never includes passwords or tokens |
| occurred_at | TIMESTAMPTZ | Event creation time, defaulting to database time |

Reservation creation, cancellation, expiration, and fulfillment events use
`entity_type = RESERVATION` and the reservation UUID as `entity_id`. Automatic
expiration uses the `System` actor snapshot and leaves `actor_user_id` null.

Indexes: `occurred_at`, `(action, occurred_at)`, and `(entity_type, entity_id)`.
No update or delete endpoint is exposed. Standalone author, category, publisher,
and department operations are covered; language currently supports creation only.
Relation changes made through a book update are also captured in the book event.

Migration `013` inserts a default active policy (₹10/day, ₹500 cap, 14-day
loan, five concurrent loans, seven-day reservation expiry); `015` adds a
default maximum of one renewal per loan. The application
uses the most recently updated active row; if none exists, it constructs a
transient policy from the corresponding environment settings. The schema does
not enforce that only one row is active.

## ratings

Implemented in migration `012_ratings`. One rating (1–5) per student per book.

| Column | Type | Constraints |
| ------ | ---- | ----------- |
| id | UUID | PK |
| book_id | UUID | FK → `books.id` ON DELETE CASCADE |
| student_id | UUID | FK → `users.id` ON DELETE CASCADE |
| score | INTEGER | CHECK between 1 and 5 |
| review_text | VARCHAR(2000), nullable | Optional written review; blank-only values are rejected |
| created_at / updated_at | TIMESTAMPTZ | Standard timestamps |

Unique constraint on `(book_id, student_id)` creates a composite unique index. A student
can attach, edit, or remove one written review alongside their rating. Removing a
rating also removes its review because both are stored on the same row.
Migration `014` also adds separate lookup indexes on `book_id` and `student_id`
to match the SQLAlchemy model metadata.

## recommendation_feedback

Added in migration `024_recommendation_feedback`. Stores a student's explicit
preference for a recommended book. A student can have one current signal per
book; saving another signal replaces it. `LIKE` titles remain eligible and
inform preference signals, while `DISMISS` titles are excluded from that
student's recommendations.

| Column | Type | Constraints / notes |
| ------ | ---- | ------------------- |
| id | UUID | Primary key |
| student_id | UUID | FK to `users.id` ON DELETE CASCADE |
| book_id | UUID | FK to `books.id` ON DELETE CASCADE |
| signal | VARCHAR(10) | CHECK: `LIKE` or `DISMISS` |
| created_at / updated_at | TIMESTAMPTZ | Standard timestamps |

Unique constraint: `(student_id, book_id)`. Index: `book_id`.

---

# Business Rules Summary

## revoked_tokens

`digest` is a SHA-256 token digest and the primary key; `expires_at` is an
indexed timestamp. Logout records the current token until it expires. Expired
entries are cleaned up during later logout requests. Password changes and resets
continue to invalidate all older tokens using `users.token_version`.

| Topic | Current behaviour | Future |
|-------|-------------------|--------|
| Overdue detection | Derived (`ISSUED` + past `due_at`, UTC calendar) | — |
| Fine calculation | Calendar days late × active policy daily rate, clamped to `max_fine_amount` | Working-day calculation via `library_calendar` (planned) |
| Loan limit | Max `max_active_loans` (active policy, default 5) concurrent loans per student | — |
| Circulation policy | Admin UI manages the active rules and records the latest editor; successful changes are captured in `audit_logs` with before/after values | Multi-tier policies (by patron / material type) |
| Reservation queue | FIFO by `reservation_date`; returns hold copies `RESERVED` for queue head; issues honor queue unless `bypass_reservation` | — |
| Session revocation | Logout revokes the current token; password reset/change bumps `users.token_version` and revokes prior tokens | Token refresh endpoint (planned) |
| QR codes | Copy labels encode `inventory_code`; student library-card QR encodes `student_code`. Frontend generates both locally. Staff scan copy codes on issue/return pages and scan student codes on the issue page; scanning does not bypass eligibility or confirmation | Student self-service issue/return is not implemented |
| Book renewal | Students can renew eligible active loans up to the admin-configured limit (default 1); the due date extends by the policy loan period | — |

---

# Planned Schema (Not Yet Implemented)

The table below is a **design target** and does not exist in current migrations.

## library_calendar

Holiday and closure dates for working-day fine calculation.

---

# Search and Recommendation Notes

Semantic search is implemented: FastEmbed `BAAI/bge-small-en-v1.5` embeddings
(384-dim) are stored in `book_embeddings` and queried by cosine similarity over
an HNSW index. Catalog changes mark affected embeddings pending and schedule
targeted background indexing. Admins can inspect indexing status, retry pending
or failed records, and start a confirmed full rebuild from `/admin/search-index`;
the offline command `uv run python -m app.scripts.reindex_embeddings` is also
available. Search analytics (`search_query_logs`) remain planned.
Recommendations use existing ratings, transactions, categories, catalog
records, and saved student feedback for ranking. Migration `024_recommendation_feedback` stores each
student's current `LIKE` or `DISMISS` signal per title in the
`recommendation_feedback` table documented above.

---

# PostgreSQL Deployment Notes

## Local development

Docker Compose (`docker-compose.yml`) uses `pgvector/pgvector:pg16`. Migrations enable `pgcrypto`, `vector`, and `pg_trgm` as required.

## Neon

Use connection string with `sslmode=require`. Run `uv run alembic upgrade head` from `backend/`.

Enable `vector` and `pg_trgm` extensions via migrations `005` and `006` (supported on Neon PostgreSQL 16).

---

# Related Documentation

- [`setup.md`](setup.md) — database setup
- [`api-spec.md`](api-spec.md) — REST API
- [`sprint-4-summary.md`](sprint-4-summary.md) — delivery history
