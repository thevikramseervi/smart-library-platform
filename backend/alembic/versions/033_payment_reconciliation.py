"""Schedule background rechecks for unresolved online fine payments."""

import sqlalchemy as sa

from alembic import op

revision = "033_payment_reconciliation"
down_revision = "032_book_merge_redirects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fine_payments", sa.Column("next_recheck_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE fine_payments SET next_recheck_at = now() WHERE status = 'pending'")
    op.alter_column(
        "fine_payments", "next_recheck_at", server_default=sa.text("now() + interval '2 minutes'")
    )
    op.create_index(
        "ix_fine_payments_due_recheck", "fine_payments", ["mode", "next_recheck_at", "id"],
        postgresql_where=sa.text("status = 'pending' AND next_recheck_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_fine_payments_due_recheck", table_name="fine_payments")
    op.drop_column("fine_payments", "next_recheck_at")
