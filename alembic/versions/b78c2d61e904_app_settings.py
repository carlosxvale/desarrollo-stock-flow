"""add persistent application settings

Revision ID: b78c2d61e904
Revises: a41b7c2d9e30
Create Date: 2026-10-28
"""

import sqlalchemy as sa

from alembic import op

revision = "b78c2d61e904"
down_revision = "a41b7c2d9e30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company_name", sa.String(length=160), nullable=False),
        sa.Column("tax_id", sa.String(length=60), nullable=True),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("low_stock_threshold", sa.Integer(), nullable=False),
        sa.Column("notification_email", sa.String(length=255), nullable=True),
        sa.Column("notify_low_stock", sa.Boolean(), nullable=False),
        sa.Column("notify_pending_users", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "INSERT INTO app_settings "
        "(id, company_name, low_stock_threshold, notify_low_stock, notify_pending_users) "
        "VALUES (1, 'StockFlow', 5, false, false)"
    )


def downgrade() -> None:
    op.drop_table("app_settings")
