"""Preview or apply a catalog merge for equivalent, checksum-valid ISBNs."""

import argparse
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, defer

from app.core.clock import utc_now
from app.core.database import SessionLocal
from app.core.isbn import canonical_isbn
from app.models.book import Book
from app.models.book_copy import BookCopy
from app.models.digital_resource import DigitalResource
from app.models.rating import Rating
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.reservation import Reservation, ReservationStatus
from app.models.transaction import Transaction, TransactionStatus
from app.services.audit_log_service import AuditLogService
from app.services.embedding_service import EmbeddingService


@dataclass
class ISBNMerge:
    isbn: str
    survivor: Book
    duplicates: list[Book]


def _merge_plan(db: Session) -> tuple[list[ISBNMerge], list[str]]:
    # The preview also works before the redirect migration has been applied.
    books = db.scalars(select(Book).options(defer(Book.merged_into_id)).where(
        Book.isbn.is_not(None), Book.deleted_at.is_(None),
    )).all()
    by_isbn: dict[str, list[Book]] = defaultdict(list)
    for book in books:
        isbn = canonical_isbn(book.isbn)
        if isbn is not None:
            by_isbn[isbn].append(book)

    plan: list[ISBNMerge] = []
    blockers: list[str] = []
    for isbn, group in sorted(by_isbn.items()):
        survivor, *duplicates = sorted(
            group, key=lambda book: (book.isbn != isbn, book.created_at, book.id)
        )
        if not duplicates and survivor.isbn == isbn:
            continue
        plan.append(ISBNMerge(isbn, survivor, duplicates))
        if not duplicates:
            continue
        if len({re.sub(r"[^\w]+", " ", book.title.casefold()).strip() for book in group}) > 1:
            blockers.append(f"{isbn}: catalog records have different titles")
        if len({book.language_id for book in group}) > 1:
            blockers.append(f"{isbn}: catalog records have different languages")
        if len({book.edition.strip().casefold() for book in group if book.edition}) > 1:
            blockers.append(f"{isbn}: catalog records have different editions")
        if len({book.publication_year for book in group if book.publication_year is not None}) > 1:
            blockers.append(f"{isbn}: catalog records have different publication years")

        book_ids = [book.id for book in group]
        reservations = db.scalars(
            select(Reservation.student_id).where(
                Reservation.book_id.in_(book_ids), Reservation.status == ReservationStatus.ACTIVE
            )
        ).all()
        ratings = db.scalars(select(Rating.student_id).where(Rating.book_id.in_(book_ids))).all()
        loans = db.scalars(
            select(Transaction.student_id)
            .join(BookCopy, Transaction.book_copy_id == BookCopy.id)
            .where(BookCopy.book_id.in_(book_ids), Transaction.status == TransactionStatus.ISSUED)
        ).all()
        resources = db.scalars(
            select(DigitalResource.id).where(DigitalResource.book_id.in_(book_ids))
        ).all()
        if any(count > 1 for count in Counter(reservations).values()):
            blockers.append(f"{isbn}: a student has multiple active reservations")
        if any(count > 1 for count in Counter(ratings).values()):
            blockers.append(f"{isbn}: a student has multiple reviews or ratings")
        if any(count > 1 for count in Counter(loans).values()):
            blockers.append(f"{isbn}: a student has multiple open loans")
        if set(reservations) & set(loans):
            blockers.append(f"{isbn}: a student has both an open loan and an active reservation")
        if len(resources) > 1:
            blockers.append(f"{isbn}: more than one digital resource is attached")
    return plan, blockers


def _move_feedback(db: Session, merge: ISBNMerge, source_ids: list[UUID]) -> dict:
    survivor_id = merge.survivor.id
    rows = db.scalars(
        select(RecommendationFeedback)
        .where(RecommendationFeedback.book_id.in_([survivor_id, *source_ids]))
        .order_by(RecommendationFeedback.updated_at.desc(), RecommendationFeedback.id)
    ).all()
    by_student: dict[UUID, list[RecommendationFeedback]] = defaultdict(list)
    for row in rows:
        by_student[row.student_id].append(row)

    moved = []
    superseded = []
    for feedback in by_student.values():
        newest = feedback[0]
        current = next((row for row in feedback if row.book_id == survivor_id), None)
        if current is None:
            moved.append({"id": str(newest.id), "from_book_id": str(newest.book_id)})
            db.execute(
                update(RecommendationFeedback)
                .where(RecommendationFeedback.id == newest.id)
                .values(book_id=survivor_id, updated_at=newest.updated_at)
            )
        elif newest.updated_at > current.updated_at:
            # Retain the older signal in the audit event and leave the source row archived.
            superseded.append({
                "id": str(current.id),
                "source_id": str(newest.id),
                "previous_signal": current.signal,
                "previous_updated_at": current.updated_at.isoformat(),
                "signal": newest.signal,
            })
            current.signal = newest.signal
            current.updated_at = newest.updated_at
    return {"moved": moved, "superseded": superseded}


def _apply_merge(db: Session, merge: ISBNMerge) -> bool:
    survivor = merge.survivor
    previous_isbn = survivor.isbn
    survivor.isbn = merge.isbn
    audit = AuditLogService(db)
    if not merge.duplicates:
        audit.record(
            actor=None, action="BOOK_UPDATED", entity_type="BOOK", entity_id=survivor.id,
            summary=f'Normalized the ISBN for "{survivor.title}"',
            details={"isbn": {"before": previous_isbn, "after": merge.isbn}},
        )
        return True

    source_ids = [book.id for book in merge.duplicates]
    filled = {}
    for field in ("description", "edition", "publication_year", "cover_image_url"):
        if getattr(survivor, field) is not None:
            continue
        value = next((getattr(book, field) for book in merge.duplicates
                      if getattr(book, field) is not None), None)
        if value is not None:
            setattr(survivor, field, value)
            filled[field] = value
    moved = {}
    for source_id in source_ids:
        moved[str(source_id)] = {
            model.__tablename__: [str(row_id) for row_id in db.scalars(
                update(model).where(model.book_id == source_id)
                .values(book_id=survivor.id, updated_at=model.updated_at).returning(model.id)
            )]
            for model in (BookCopy, Reservation, Rating, DigitalResource)
        }
        if moved[str(source_id)][DigitalResource.__tablename__]:
            survivor.is_digital = True

    feedback = _move_feedback(db, merge, source_ids)
    db.execute(update(Book).where(Book.merged_into_id.in_(source_ids)).values(
        merged_into_id=survivor.id
    ))
    now = utc_now()
    for book in merge.duplicates:
        book.deleted_at = now
        book.merged_into_id = survivor.id

    audit.record(
        actor=None, action="BOOK_MERGED", entity_type="BOOK", entity_id=survivor.id,
        summary=f'Merged duplicate catalog records for "{survivor.title}"',
        details={
            "isbn": merge.isbn,
            "previous_isbn": previous_isbn,
            "retired_books": [{"id": str(book.id), "isbn": book.isbn} for book in merge.duplicates],
            "moved": moved,
            "feedback": feedback,
            "filled_fields": list(filled),
        },
    )
    return previous_isbn != merge.isbn or bool(filled.keys() - {"cover_image_url"})


def run(db: Session, *, expected_merges: int | None = None) -> tuple[list[ISBNMerge], list[str]]:
    """Preview with no writes, or apply the reviewed plan inside the caller's transaction."""
    if expected_merges is not None:
        db.execute(text("SET LOCAL lock_timeout = '5s'"))
        db.execute(text(
            "LOCK TABLE books, book_copies, transactions, reservations, ratings, "
            "recommendation_feedback, digital_resources IN SHARE ROW EXCLUSIVE MODE"
        ))
    plan, blockers = _merge_plan(db)
    if expected_merges is not None:
        merges = sum(len(merge.duplicates) for merge in plan)
        if merges != expected_merges:
            blockers.append(f"Expected {expected_merges} duplicate records, found {merges}")
        if not blockers:
            changed_search_books = []
            for merge in plan:
                if _apply_merge(db, merge):
                    changed_search_books.append(merge.survivor.id)
            db.flush()
            if changed_search_books:
                EmbeddingService(db).mark_books_pending(changed_search_books)
            db.flush()
    return plan, blockers


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the reviewed merge plan")
    parser.add_argument("--expect-merges", type=int, help="Expected number of records to retire")
    args = parser.parse_args()
    if args.apply and (args.expect_merges is None or args.expect_merges < 0):
        parser.error("--apply requires --expect-merges with the dry-run duplicate count")

    with SessionLocal() as db:
        plan, blockers = run(db, expected_merges=args.expect_merges if args.apply else None)
        for merge in plan:
            changes = ", ".join(f"{book.isbn} ({book.id})" for book in merge.duplicates)
            print(f"{merge.isbn} {merge.survivor.title} [{merge.survivor.id}] <- "
                  f"{changes or merge.survivor.isbn}")
        for blocker in blockers:
            print(f"Blocked: {blocker}")
        if blockers:
            raise SystemExit(1)
        if args.apply:
            db.commit()
        print(f"{'Applied' if args.apply else 'Preview'}: "
              f"{sum(len(merge.duplicates) for merge in plan)} duplicate records, "
              f"{sum(not merge.duplicates for merge in plan)} standalone ISBN updates")


if __name__ == "__main__":
    main()
