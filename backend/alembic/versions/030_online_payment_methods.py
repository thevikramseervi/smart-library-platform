"""Add card and net banking payment methods."""

from alembic import op

revision = "030_online_payment_methods"
down_revision = "029_cash_payment_method"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_fines_payment_method", "fines", type_="check")
    op.create_check_constraint(
        "ck_fines_payment_method",
        "fines",
        "payment_method IS NULL OR (paid AND payment_method IN "
        "('ONLINE', 'DESK', 'CASH', 'UPI', 'CARD', 'NETBANKING'))",
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM fines WHERE payment_method IN ('CARD', 'NETBANKING')) THEN
                RAISE EXCEPTION 'Cannot downgrade with recorded card or net banking payments';
            END IF;
        END $$;
    """)
    op.drop_constraint("ck_fines_payment_method", "fines", type_="check")
    op.create_check_constraint(
        "ck_fines_payment_method",
        "fines",
        "payment_method IS NULL OR (paid AND payment_method IN "
        "('ONLINE', 'DESK', 'CASH', 'UPI'))",
    )
