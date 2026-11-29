"""Allow staff to record cash payments."""

from alembic import op

revision = "029_cash_payment_method"
down_revision = "028_fine_payment_method"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_fines_payment_method", "fines", type_="check")
    op.create_check_constraint(
        "ck_fines_payment_method",
        "fines",
        "payment_method IS NULL OR (paid AND payment_method IN ('ONLINE', 'DESK', 'CASH', 'UPI'))",
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM fines WHERE payment_method IN ('CASH', 'UPI')) THEN
                RAISE EXCEPTION 'Cannot downgrade with recorded cash or UPI payments';
            END IF;
        END $$;
    """)
    op.drop_constraint("ck_fines_payment_method", "fines", type_="check")
    op.create_check_constraint(
        "ck_fines_payment_method",
        "fines",
        "payment_method IS NULL OR (paid AND payment_method IN ('ONLINE', 'DESK'))",
    )
