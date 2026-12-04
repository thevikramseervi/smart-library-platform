"""Keep retired duplicate book URLs linked to their surviving catalog book."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "032_book_merge_redirects"
down_revision = "031_email_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_books_active_isbn", "books", ["isbn"], unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_constraint("books_isbn_key", "books", type_="unique")
    op.add_column("books", sa.Column("merged_into_id", postgresql.UUID(), nullable=True))
    op.create_foreign_key("fk_books_merged_into", "books", "books", ["merged_into_id"], ["id"])
    op.create_index("ix_books_merged_into_id", "books", ["merged_into_id"])
    op.create_check_constraint(
        "ck_books_merged_record_archived", "books",
        "merged_into_id IS NULL OR (merged_into_id <> id AND deleted_at IS NOT NULL)",
    )


def downgrade() -> None:
    op.execute(sa.text("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM books WHERE merged_into_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Restore the pre-merge catalog before removing book redirects';
            END IF;
        END $$;
    """))
    op.create_unique_constraint("books_isbn_key", "books", ["isbn"])
    op.drop_index("uq_books_active_isbn", table_name="books")
    op.drop_constraint("ck_books_merged_record_archived", "books", type_="check")
    op.drop_index("ix_books_merged_into_id", table_name="books")
    op.drop_constraint("fk_books_merged_into", "books", type_="foreignkey")
    op.drop_column("books", "merged_into_id")
