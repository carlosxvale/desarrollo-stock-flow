"""rename the regular role and add product image references"""

import sqlalchemy as sa

from alembic import op

revision = "d8e8f91a2c30"
down_revision = "b78c2d61e904"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("image_filename", sa.String(length=80), nullable=True))
    op.execute("UPDATE users SET role = 'EMPLEADO' WHERE role = 'USUARIO'")


def downgrade() -> None:
    op.execute("UPDATE users SET role = 'USUARIO' WHERE role = 'EMPLEADO'")
    op.drop_column("products", "image_filename")
