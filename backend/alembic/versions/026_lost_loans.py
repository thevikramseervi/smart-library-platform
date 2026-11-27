"""Record lost loans and separate replacement charges."""

import sqlalchemy as sa

from alembic import op

revision = "026_lost_loans"
down_revision = "025_revoked_tokens"
branch_labels = None
depends_on = None


_NOTIFICATION_TYPES = (
    "'BOOK_ISSUED', 'BOOK_RETURNED', 'RESERVATION_READY', "
    "'DUE_SOON', 'LOAN_OVERDUE', 'FINE_RECORDED', 'FINE_PAID'"
)


def upgrade() -> None:
    op.execute("ALTER TYPE transactionstatus ADD VALUE IF NOT EXISTS 'LOST'")
    op.add_column("transactions", sa.Column("lost_at", sa.DateTime(timezone=True)))
    op.add_column("transactions", sa.Column("loss_reported_on", sa.Date()))
    op.add_column(
        "fines", sa.Column("kind", sa.String(16), nullable=False, server_default="OVERDUE")
    )
    op.create_check_constraint("ck_fines_kind", "fines", "kind IN ('OVERDUE', 'REPLACEMENT')")
    op.drop_constraint("fines_transaction_id_key", "fines", type_="unique")
    op.create_unique_constraint("uq_fines_transaction_kind", "fines", ["transaction_id", "kind"])
    op.drop_constraint("ck_notifications_type", "notifications", type_="check")
    op.create_check_constraint(
        "ck_notifications_type",
        "notifications",
        f"notification_type IN ({_NOTIFICATION_TYPES}, 'BOOK_DECLARED_LOST')",
    )


def downgrade() -> None:
    # Refuse to discard recorded losses and charges.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM transactions WHERE lost_at IS NOT NULL OR status::text = 'LOST'
            )
               OR EXISTS (SELECT 1 FROM fines WHERE kind = 'REPLACEMENT') THEN
                RAISE EXCEPTION 'Cannot downgrade with recorded lost loans or replacement charges';
            END IF;
        END $$;
    """)
    op.drop_constraint("uq_fines_transaction_kind", "fines", type_="unique")
    op.create_unique_constraint("fines_transaction_id_key", "fines", ["transaction_id"])
    op.drop_constraint("ck_fines_kind", "fines", type_="check")
    op.drop_column("fines", "kind")
    op.drop_column("transactions", "loss_reported_on")
    op.drop_column("transactions", "lost_at")
    op.drop_constraint("ck_notifications_type", "notifications", type_="check")
    op.create_check_constraint(
        "ck_notifications_type", "notifications", f"notification_type IN ({_NOTIFICATION_TYPES})"
    )
    # PostgreSQL does not support dropping an individual enum value.
