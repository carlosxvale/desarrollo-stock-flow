"""add persistent user profile images"""

import sqlalchemy as sa

from alembic import op

revision = "c36f3df76412"
down_revision = "d8e8f91a2c30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("profile_image_filename", sa.String(length=80), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "profile_image_filename")
