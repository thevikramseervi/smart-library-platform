"""Record how fine payments were collected."""

import sqlalchemy as sa

from alembic import op

revision = "028_fine_payment_method"
down_revision = "027_fine_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fines", sa.Column("payment_method", sa.String(16), nullable=True))
    op.create_check_constraint(
        "ck_fines_payment_method", "fines",
        "payment_method IS NULL OR (paid AND payment_method IN ('ONLINE', 'DESK'))",
    )
    op.execute("""
        UPDATE fines SET payment_method = 'ONLINE'
        WHERE paid AND EXISTS (
            SELECT 1 FROM fine_payment_items i
            JOIN fine_payments p ON p.id = i.payment_id
            WHERE i.fine_id = fines.id AND p.status = 'paid'
        )
    """)


def downgrade() -> None:
    op.drop_constraint("ck_fines_payment_method", "fines", type_="check")
    op.drop_column("fines", "payment_method")
