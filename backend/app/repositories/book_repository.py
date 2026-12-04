"""Book repository."""

import re
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.isbn import equivalent_isbns
from app.core.sql import contains_pattern
from app.models.author import Author
from app.models.book import Book
from app.models.book_copy import BookCopy, BookCopyStatus
from app.models.publisher import Publisher
from app.repositories.base import BaseRepository


class BookRepository(BaseRepository[Book]):
    """Database access for books."""

    def __init__(self, db: Session) -> None:
        super().__init__(Book, db)

    def _with_relations(self):
        """Base select with eager-loaded relations."""
        return self._with_catalog_relations().options(selectinload(Book.copies))

    @staticmethod
    def _with_catalog_relations():
        """Load the book metadata used in list and detail responses."""
        return select(Book).options(
            joinedload(Book.publisher),
            joinedload(Book.language),
            selectinload(Book.authors),
            selectinload(Book.categories),
        )

    def get_active_by_id(self, book_id: UUID) -> Book | None:
        """Fetch a non-deleted book with relations."""
        statement = self._with_relations().where(
            Book.id == book_id,
            Book.deleted_at.is_(None),
        )
        return self.db.execute(statement).unique().scalar_one_or_none()

    def get_active_or_merged(self, book_id: UUID) -> Book | None:
        """Read a book using either its current ID or a retired duplicate ID."""
        target_id = (
            select(func.coalesce(Book.merged_into_id, Book.id))
            .where(Book.id == book_id)
            .correlate(None)
            .scalar_subquery()
        )
        statement = self._with_relations().where(
            Book.id == target_id, Book.deleted_at.is_(None),
        )
        return self.db.execute(statement).unique().scalar_one_or_none()

    @staticmethod
    def _compact_isbn():
        return func.regexp_replace(func.lower(Book.isbn), r"[^a-z0-9]", "", "g")

    def get_by_isbn(self, isbn: str, *, exclude_id: UUID | None = None) -> Book | None:
        """Find a non-deleted book with this ISBN or an equivalent ISBN."""
        equivalents = equivalent_isbns(isbn)
        isbn_match = (
            self._compact_isbn().in_([form.lower() for form in equivalents])
            if equivalents else Book.isbn == isbn
        )
        statement = select(Book).where(
            isbn_match,
            Book.deleted_at.is_(None),
        )
        if exclude_id is not None:
            statement = statement.where(Book.id != exclude_id)
        return self.db.scalar(statement.order_by(Book.isbn, Book.id).limit(1))

    def list_books(
        self,
        *,
        page: int,
        page_size: int,
        q: str | None = None,
        category_id: UUID | None = None,
        author_id: UUID | None = None,
        publisher_id: UUID | None = None,
        language_id: UUID | None = None,
        is_digital: bool | None = None,
        sort: str | None = None,
    ) -> tuple[list[Book], int]:
        """Return paginated non-deleted books with optional filters."""
        id_query = select(Book.id).where(Book.deleted_at.is_(None))

        if category_id is not None:
            id_query = id_query.where(Book.categories.any(id=category_id))

        if author_id is not None:
            id_query = id_query.where(Book.authors.any(id=author_id))

        if publisher_id is not None:
            id_query = id_query.where(Book.publisher_id == publisher_id)

        if language_id is not None:
            id_query = id_query.where(Book.language_id == language_id)

        if is_digital is not None:
            id_query = id_query.where(Book.is_digital.is_(is_digital))

        if q:
            pattern = contains_pattern(q)
            normalized_isbn_query = re.sub(r"[^a-z0-9]", "", q.casefold())
            equivalents = equivalent_isbns(q)
            isbn_match = (
                self._compact_isbn().ilike(contains_pattern(normalized_isbn_query))
                if len(normalized_isbn_query) >= 10
                else False
            )
            if equivalents:
                isbn_match = or_(
                    isbn_match, self._compact_isbn().in_([form.lower() for form in equivalents]),
                )
            id_query = (
                id_query.outerjoin(Book.authors)
                .outerjoin(Book.publisher)
                .where(
                    or_(
                        Book.title.ilike(pattern),
                        Book.isbn.ilike(pattern),
                        isbn_match,
                        Author.name.ilike(pattern),
                        Publisher.name.ilike(pattern),
                    )
                )
            )

        id_query = id_query.distinct()
        total = self.db.execute(select(func.count()).select_from(id_query.subquery())).scalar_one()

        sort_field = sort.lstrip("-") if sort else "title"
        descending = sort.startswith("-") if sort else False
        order_column = {
            "title": Book.title,
            "publication_year": Book.publication_year,
            "created_at": Book.created_at,
        }.get(sort_field, Book.title)
        order = order_column.desc() if descending else order_column.asc()

        book_ids_subq = id_query.subquery()
        statement = (
            self._with_catalog_relations()
            .join(book_ids_subq, Book.id == book_ids_subq.c.id)
            .order_by(order)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list(self.db.execute(statement).unique().scalars().all())
        return items, total

    def create(self, book: Book) -> Book:
        """Persist a new book."""
        self.db.add(book)
        self.db.flush()
        return book

    def sync_authors(self, book: Book, authors: list[Author]) -> None:
        """Replace book author associations."""
        book.authors = authors
        self.db.flush()

    def sync_categories(self, book: Book, categories: list) -> None:
        """Replace book category associations."""
        book.categories = categories
        self.db.flush()

    def get_copy_counts(self, book_id: UUID) -> tuple[int, int]:
        """Return total and available copy counts for a book."""
        available_count = func.coalesce(
            func.sum(case((BookCopy.status == BookCopyStatus.AVAILABLE, 1), else_=0)),
            0,
        )
        statement = (
            select(func.count(BookCopy.id), available_count)
            .where(BookCopy.book_id == book_id)
        )
        total, available = self.db.execute(statement).one()
        return int(total), int(available)

    def get_copy_counts_by_book_ids(
        self, book_ids: list[UUID]
    ) -> dict[UUID, tuple[int, int]]:
        """Return total and available copy counts for a batch of books."""
        counts = {book_id: (0, 0) for book_id in book_ids}
        if not book_ids:
            return counts

        available_count = func.coalesce(
            func.sum(case((BookCopy.status == BookCopyStatus.AVAILABLE, 1), else_=0)),
            0,
        )
        statement = (
            select(BookCopy.book_id, func.count(BookCopy.id), available_count)
            .where(BookCopy.book_id.in_(book_ids))
            .group_by(BookCopy.book_id)
        )
        counts.update(
            {
                book_id: (int(total), int(available))
                for book_id, total, available in self.db.execute(statement)
            }
        )
        return counts

    def count_circulating_copies(self, book_id: UUID) -> int:
        """Return count of copies that are available or currently on loan."""
        statement = (
            select(func.count())
            .select_from(BookCopy)
            .where(
                BookCopy.book_id == book_id,
                BookCopy.status.in_([BookCopyStatus.AVAILABLE, BookCopyStatus.BORROWED]),
            )
        )
        return self.db.execute(statement).scalar_one()
