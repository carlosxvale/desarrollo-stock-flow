"""store images in the database and allow purchases without suppliers"""

import sqlalchemy as sa

from alembic import op

revision = "f4626ec1d318"
down_revision = "c36f3df76412"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("purchases") as batch_op:
        batch_op.alter_column("supplier_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("products", sa.Column("image_data", sa.LargeBinary(), nullable=True))
    op.add_column("users", sa.Column("profile_image_data", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    purchases_without_supplier = bind.execute(
        sa.text("SELECT COUNT(*) FROM purchases WHERE supplier_id IS NULL")
    ).scalar_one()
    if purchases_without_supplier:
        raise RuntimeError(
            "Cannot require a supplier while purchases without suppliers exist."
        )
    op.drop_column("users", "profile_image_data")
    op.drop_column("products", "image_data")
    with op.batch_alter_table("purchases") as batch_op:
        batch_op.alter_column("supplier_id", existing_type=sa.Integer(), nullable=False)
