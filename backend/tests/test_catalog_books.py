"""Catalog book endpoint tests."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.book import Book
from app.models.book_copy import BookCopy, BookCopyStatus
from app.models.category import Category
from app.models.digital_resource import DigitalResource
from app.models.rating import Rating
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.reservation import Reservation, ReservationStatus
from app.models.transaction import Transaction, TransactionStatus
from app.models.user import User
from app.repositories.recommendation_repository import RecommendationRepository
from app.scripts.merge_isbn_duplicates import run as merge_isbn_duplicates


@pytest.fixture
def admin_token(client: TestClient) -> str:
    """Return a valid admin JWT."""
    response = client.post(
        "/api/v1/auth/login",
        json={"email": settings.DEV_ADMIN_EMAIL, "password": settings.DEV_ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


@pytest.fixture
def student_token(client: TestClient) -> str:
    """Return a valid student JWT."""
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "student@library.local", "password": "student123456"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


@pytest.fixture
def catalog_setup(client: TestClient, admin_token: str) -> dict:
    """Create publisher, author, category, and language for book tests."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    suffix = uuid.uuid4().hex[:8]

    languages = client.get("/api/v1/languages", headers=headers).json()
    english = next(lang for lang in languages if lang["code"] == "en")

    publisher = client.post(
        "/api/v1/publishers",
        headers=headers,
        json={"name": f"Book Test Publisher {suffix}"},
    ).json()

    author = client.post(
        "/api/v1/authors",
        headers=headers,
        json={"name": f"Book Test Author {suffix}"},
    ).json()

    category = client.post(
        "/api/v1/categories",
        headers=headers,
        json={"name": f"Book Test Category {suffix}", "description": "Testing"},
    ).json()

    return {
        "language_id": english["id"],
        "publisher_id": publisher["id"],
        "author_id": author["id"],
        "category_id": category["id"],
        "author_name": author["name"],
        "publisher_name": publisher["name"],
    }


def test_create_book_with_relations(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """Admin can create a book linked to authors and categories."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "title": "Test Book Title",
        "isbn": f"978-{uuid.uuid4().hex[:10]}",
        "publisher_id": catalog_setup["publisher_id"],
        "language_id": catalog_setup["language_id"],
        "author_ids": [catalog_setup["author_id"]],
        "category_ids": [catalog_setup["category_id"]],
        "publication_year": 2024,
    }

    response = client.post("/api/v1/books", headers=headers, json=payload)

    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Test Book Title"
    assert len(data["authors"]) == 1
    assert len(data["categories"]) == 1
    assert data["copy_count"] == 0
    assert data["total_copies"] == 0
    assert data["available_copies"] == 0


def test_isbn_forms_store_and_search_the_same_book(
    client: TestClient, admin_token: str, catalog_setup: dict,
) -> None:
    headers = {"Authorization": f"Bearer {admin_token}"}
    payload = {
        "title": "ISBN Alias Search Test",
        "isbn": "0-8044-2957-X",
        "publisher_id": catalog_setup["publisher_id"],
        "language_id": catalog_setup["language_id"],
        "author_ids": [catalog_setup["author_id"]],
        "category_ids": [catalog_setup["category_id"]],
    }
    create = client.post("/api/v1/books", headers=headers, json=payload)
    assert create.status_code == 201, create.json()
    book = create.json()
    assert book["isbn"] == "9780804429573"

    for query in ("0 8044 2957 x", "978-0-8044-2957-3"):
        keyword = client.get("/api/v1/books", headers=headers, params={"q": query})
        assert [item["id"] for item in keyword.json()["items"]] == [book["id"]]
        semantic = client.get("/api/v1/books/search", headers=headers, params={"q": query})
        assert [item["id"] for item in semantic.json()["results"]] == [book["id"]]
        assert not semantic.json()["used_semantic"]

    duplicate = client.post(
        "/api/v1/books", headers=headers, json={**payload, "isbn": "9780804429573"}
    )
    assert duplicate.status_code == 409


def test_merge_isbn_duplicates_preserves_catalog_history(
    client: TestClient, db_session: Session, admin_token: str, catalog_setup: dict,
) -> None:
    fields = {
        "title": "Catalog merge test",
        "publisher_id": uuid.UUID(catalog_setup["publisher_id"]),
        "language_id": uuid.UUID(catalog_setup["language_id"]),
    }
    category = db_session.get(Category, uuid.UUID(catalog_setup["category_id"]))
    assert category is not None
    survivor = Book(isbn="9780804429573", categories=[category], **fields)
    duplicate = Book(
        isbn="080442957X", description="Verified description", categories=[category], **fields,
    )
    standalone = Book(isbn="0306406152", **fields)
    now = datetime.now(UTC)
    archived = Book(isbn="9780306406157", deleted_at=now, **fields)
    db_session.add_all([survivor, duplicate, standalone, archived])
    db_session.flush()
    student_id = db_session.scalar(select(User.id).where(User.email == "student@library.local"))
    admin_id = db_session.scalar(select(User.id).where(User.email == settings.DEV_ADMIN_EMAIL))
    assert student_id is not None and admin_id is not None
    copy = BookCopy(
        book_id=duplicate.id, inventory_code="MERGE-TEST-1", qr_code_value="MERGE-QR-1",
        status=BookCopyStatus.AVAILABLE,
    )
    reservation = Reservation(
        book_id=duplicate.id, student_id=student_id, reservation_date=now,
        expiry_date=now + timedelta(days=7), status=ReservationStatus.FULFILLED,
    )
    review = Rating(book_id=duplicate.id, student_id=student_id, score=5, review_text="Excellent")
    resource = DigitalResource(
        book_id=duplicate.id, storage_key="private/legacy.pdf",
        original_filename="legacy.pdf", file_size=100,
    )
    older = RecommendationFeedback(
        book_id=survivor.id, student_id=student_id, signal="LIKE",
        updated_at=now - timedelta(days=1),
    )
    newer = RecommendationFeedback(
        book_id=duplicate.id, student_id=student_id, signal="DISMISS", updated_at=now
    )
    other_student_id = db_session.scalar(
        select(User.id).where(User.email == "student2@library.local")
    )
    assert other_student_id is not None
    archived_like = RecommendationFeedback(
        book_id=duplicate.id, student_id=other_student_id, signal="LIKE",
        updated_at=now - timedelta(days=1),
    )
    retained_dismissal = RecommendationFeedback(
        book_id=survivor.id, student_id=other_student_id, signal="DISMISS", updated_at=now,
    )
    db_session.add_all([
        copy, reservation, review, resource, older, newer, archived_like, retained_dismissal,
    ])
    archived_copy = BookCopy(
        book_id=archived.id, inventory_code="ARCHIVED-TEST-1", qr_code_value="ARCHIVED-QR-1",
        status=BookCopyStatus.RETIRED,
    )
    db_session.add(archived_copy)
    db_session.flush()
    loan = Transaction(
        book_copy_id=copy.id, student_id=student_id, issued_by=admin_id,
        issued_at=now - timedelta(days=1), due_at=now.date(), status=TransactionStatus.RETURNED,
        returned_at=now, reservation_id=reservation.id,
    )
    db_session.add(loan)
    db_session.flush()

    preview, blockers = merge_isbn_duplicates(db_session)
    assert not blockers
    assert sum(len(item.duplicates) for item in preview) == 1
    assert duplicate.deleted_at is None

    conflicting_review = Rating(book_id=survivor.id, student_id=student_id, score=4)
    db_session.add(conflicting_review)
    db_session.flush()
    _, blockers = merge_isbn_duplicates(db_session, expected_merges=1)
    assert any("multiple reviews" in blocker for blocker in blockers)
    assert duplicate.deleted_at is None and standalone.isbn == "0306406152"
    db_session.delete(conflicting_review)
    db_session.flush()

    _, blockers = merge_isbn_duplicates(db_session, expected_merges=1)
    assert not blockers
    db_session.commit()
    assert duplicate.deleted_at is not None and duplicate.merged_into_id == survivor.id
    assert duplicate.isbn == "080442957X" and standalone.isbn == "9780306406157"
    assert archived.isbn == standalone.isbn and archived.deleted_at == now
    assert archived.merged_into_id is None and archived_copy.book_id == archived.id
    assert survivor.description == "Verified description" and survivor.is_digital
    assert all(row.book_id == survivor.id for row in (copy, reservation, review, resource))
    assert loan.book_copy_id == copy.id and loan.reservation_id == reservation.id
    assert reservation.reservation_date == now and review.review_text == "Excellent"
    assert resource.storage_key == "private/legacy.pdf" and copy.qr_code_value == "MERGE-QR-1"
    assert older.signal == newer.signal == "DISMISS" and older.updated_at == now
    assert newer.book_id == duplicate.id
    assert archived_like.book_id == duplicate.id and archived_like.signal == "LIKE"
    recommendations = RecommendationRepository(db_session)
    assert recommendations.get_category_preferences(other_student_id)[1] == {}
    assert recommendations.get_positive_seed_weights_by_signal(other_student_id)["likes"] == {}
    assert merge_isbn_duplicates(db_session, expected_merges=0) == ([], [])

    headers = {"Authorization": f"Bearer {admin_token}"}
    old_url = client.get(f"/api/v1/books/{duplicate.id}", headers=headers)
    assert old_url.status_code == 200, old_url.json()
    assert old_url.json()["id"] == str(survivor.id)
    assert old_url.json()["total_copies"] == 1
    audit = client.get("/api/v1/audit-logs", headers=headers, params={"action": "BOOK_MERGED"})
    events = audit.json()["items"]
    event = next(item for item in events if item["entity_id"] == str(survivor.id))
    assert event["details"]["feedback"]["superseded"][0]["previous_signal"] == "LIKE"


def test_book_update_can_clear_optional_metadata(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """Explicit null values from the edit form clear nullable book fields."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    created = client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "title": "Clearable Metadata Book",
            "isbn": f"978-{uuid.uuid4().hex[:10]}",
            "publisher_id": catalog_setup["publisher_id"],
            "language_id": catalog_setup["language_id"],
            "edition": "Second",
            "publication_year": 2024,
            "description": "A description to remove",
            "cover_image_url": "https://covers.example.test/book.jpg",
        },
    )
    assert created.status_code == 201

    updated = client.put(
        f"/api/v1/books/{created.json()['id']}",
        headers=headers,
        json={
            "isbn": None,
            "edition": None,
            "publication_year": None,
            "description": None,
            "cover_image_url": None,
        },
    )

    assert updated.status_code == 200
    fields = ("isbn", "edition", "publication_year", "description", "cover_image_url")
    assert {field: updated.json()[field] for field in fields} == {
        "isbn": None,
        "edition": None,
        "publication_year": None,
        "description": None,
        "cover_image_url": None,
    }


def test_duplicate_isbn_rejected(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """Duplicate ISBN should return 409."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    isbn = f"978-{uuid.uuid4().hex[:10]}"
    payload = {
        "title": "First Book",
        "isbn": isbn,
        "publisher_id": catalog_setup["publisher_id"],
        "language_id": catalog_setup["language_id"],
    }
    client.post("/api/v1/books", headers=headers, json=payload)

    duplicate = client.post(
        "/api/v1/books",
        headers=headers,
        json={**payload, "title": "Second Book"},
    )

    assert duplicate.status_code == 409


def test_book_search_by_author_and_publisher(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """Search q should match author and publisher names."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "title": "Searchable Book",
            "publisher_id": catalog_setup["publisher_id"],
            "language_id": catalog_setup["language_id"],
            "author_ids": [catalog_setup["author_id"]],
        },
    )

    by_author = client.get(
        "/api/v1/books",
        headers=headers,
        params={"q": catalog_setup["author_name"]},
    )
    assert by_author.status_code == 200
    assert by_author.json()["total"] >= 1

    by_publisher = client.get(
        "/api/v1/books",
        headers=headers,
        params={"q": catalog_setup["publisher_name"]},
    )
    assert by_publisher.status_code == 200
    assert by_publisher.json()["total"] >= 1


def test_book_search_by_isbn_ignores_formatting(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """An unformatted ISBN query finds the same ISBN stored with separators."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    created = client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "title": "Formatted ISBN Search Book",
            "isbn": "978-0-13-235088-4",
            "publisher_id": catalog_setup["publisher_id"],
            "language_id": catalog_setup["language_id"],
        },
    )
    assert created.status_code == 201

    response = client.get(
        "/api/v1/books",
        headers=headers,
        params={"q": "9780132350884"},
    )

    assert response.status_code == 200
    assert any(book["id"] == created.json()["id"] for book in response.json()["items"])


def test_book_soft_delete_hidden_from_list(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """Soft deleted books should not appear in list."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    create_response = client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "title": "Delete Me Book",
            "publisher_id": catalog_setup["publisher_id"],
            "language_id": catalog_setup["language_id"],
        },
    )
    book_id = create_response.json()["id"]

    delete_response = client.delete(f"/api/v1/books/{book_id}", headers=headers)
    assert delete_response.status_code == 204

    get_response = client.get(f"/api/v1/books/{book_id}", headers=headers)
    assert get_response.status_code == 404


def test_student_can_list_books(client: TestClient, student_token: str) -> None:
    """Student can read book list."""
    response = client.get(
        "/api/v1/books",
        headers={"Authorization": f"Bearer {student_token}"},
    )

    assert response.status_code == 200
    assert "items" in response.json()


def test_book_list_filters_publisher_language_and_format(
    client: TestClient,
    admin_token: str,
    catalog_setup: dict,
) -> None:
    """Publisher, language, and format filters narrow books independently."""
    headers = {"Authorization": f"Bearer {admin_token}"}
    suffix = uuid.uuid4().hex[:8]
    publisher = client.post(
        "/api/v1/publishers", headers=headers, json={"name": f"Other Publisher {suffix}"}
    ).json()
    language = client.post(
        "/api/v1/languages",
        headers=headers,
        json={"name": f"Test Language {suffix}", "code": f"tl-{suffix}"},
    ).json()
    common = {
        "publisher_id": catalog_setup["publisher_id"],
        "language_id": catalog_setup["language_id"],
    }
    physical = client.post(
        "/api/v1/books",
        headers=headers,
        json={"title": f"Physical Filter {suffix}", **common},
    ).json()
    digital = client.post(
        "/api/v1/books",
        headers=headers,
        json={
            "title": f"Digital Filter {suffix}",
            "publisher_id": publisher["id"],
            "language_id": language["id"],
            "is_digital": True,
        },
    ).json()

    cases = [
        ({"publisher_id": publisher["id"]}, digital["id"]),
        ({"language_id": language["id"]}, digital["id"]),
        ({"is_digital": "true"}, digital["id"]),
        ({"is_digital": "false"}, physical["id"]),
    ]
    for params, expected_id in cases:
        response = client.get("/api/v1/books", headers=headers, params=params)
        assert response.status_code == 200
        ids = {book["id"] for book in response.json()["items"]}
        assert expected_id in ids
        assert (digital["id"] if expected_id == physical["id"] else physical["id"]) not in ids


def test_student_cannot_create_book(
    client: TestClient,
    student_token: str,
    catalog_setup: dict,
) -> None:
    """Student cannot create books."""
    response = client.post(
        "/api/v1/books",
        headers={"Authorization": f"Bearer {student_token}"},
        json={
            "title": "Forbidden Book",
            "publisher_id": catalog_setup["publisher_id"],
            "language_id": catalog_setup["language_id"],
        },
    )

    assert response.status_code == 403
