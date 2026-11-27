"""Store hosted checkout attempts and their selected fines."""

import sqlalchemy as sa

from alembic import op

revision = "027_fine_payments"
down_revision = "026_lost_loans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fine_payments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("student_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("provider_link_id", sa.String(64), nullable=False, unique=True),
        sa.Column("provider_payment_id", sa.String(64), unique=True),
        sa.Column("checkout_url", sa.String(512), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("amount_paise > 0", name="ck_fine_payments_amount"),
        sa.CheckConstraint("mode IN ('test', 'live')", name="ck_fine_payments_mode"),
        sa.CheckConstraint(
            "status IN ('pending', 'paid', 'cancelled', 'expired')",
            name="ck_fine_payments_status",
        ),
    )
    op.create_index(
        "uq_fine_payments_pending_student",
        "fine_payments",
        ["student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_fine_payments_student_created", "fine_payments", ["student_id", "created_at"]
    )
    op.create_table(
        "fine_payment_items",
        sa.Column(
            "payment_id",
            sa.Uuid(),
            sa.ForeignKey("fine_payments.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("fine_id", sa.Uuid(), sa.ForeignKey("fines.id"), primary_key=True),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="ck_fine_payment_items_amount"),
    )
    op.create_index("ix_fine_payment_items_fine_id", "fine_payment_items", ["fine_id"])


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM fine_payments) THEN
                RAISE EXCEPTION 'Cannot downgrade while fine payment records exist';
            END IF;
        END $$;
    """)
    op.drop_table("fine_payment_items")
    op.drop_table("fine_payments")
