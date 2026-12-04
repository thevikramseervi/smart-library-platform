"""Book database model."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.author import Author
    from app.models.book_copy import BookCopy
    from app.models.book_embedding import BookEmbedding
    from app.models.category import Category
    from app.models.language import Language
    from app.models.publisher import Publisher
    from app.models.rating import Rating
    from app.models.reservation import Reservation


class Book(Base, UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    """Library catalog book."""

    __tablename__ = "books"
    __table_args__ = (
        Index("ix_books_isbn", "isbn"),
        Index(
            "uq_books_active_isbn", "isbn", unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint(
            "merged_into_id IS NULL OR (merged_into_id <> id AND deleted_at IS NOT NULL)",
            name="ck_books_merged_record_archived",
        ),
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    isbn: Mapped[str | None] = mapped_column(String(50), nullable=True)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("books.id", name="fk_books_merged_into"),
        index=True,
    )
    publisher_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("publishers.id"),
        nullable=False,
    )
    language_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("languages.id"),
        nullable=False,
    )
    edition: Mapped[str | None] = mapped_column(String(50), nullable=True)
    publication_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_digital: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)

    publisher: Mapped["Publisher"] = relationship("Publisher", back_populates="books")
    language: Mapped["Language"] = relationship("Language", back_populates="books")
    authors: Mapped[list["Author"]] = relationship(
        "Author",
        secondary="book_authors",
        back_populates="books",
    )
    categories: Mapped[list["Category"]] = relationship(
        "Category",
        secondary="book_categories",
        back_populates="books",
    )
    copies: Mapped[list["BookCopy"]] = relationship("BookCopy", back_populates="book")
    reservations: Mapped[list["Reservation"]] = relationship("Reservation", back_populates="book")
    embedding: Mapped["BookEmbedding | None"] = relationship(
        "BookEmbedding",
        back_populates="book",
        uselist=False,
    )
    ratings: Mapped[list["Rating"]] = relationship("Rating", back_populates="book")
