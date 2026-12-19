"""support products sold by weight and optional VAT"""

import sqlalchemy as sa

from alembic import op

revision = "3c80d941b562"
down_revision = "6bd0df14bfe2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("products") as batch_op:
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )
        batch_op.add_column(
            sa.Column(
                "unit_type",
                sa.String(length=10),
                server_default=sa.text("'UNIDAD'"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "sale_price_per_kg",
                sa.Numeric(12, 2),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "sale_price_per_lb",
                sa.Numeric(12, 2),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "vat_rate",
                sa.Numeric(5, 2),
                server_default=sa.text("0"),
                nullable=False,
            )
        )

    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )

    with op.batch_alter_table("sale_items") as batch_op:
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )
        batch_op.add_column(
            sa.Column(
                "unit",
                sa.String(length=10),
                server_default=sa.text("'UNIDAD'"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "tax_rate",
                sa.Numeric(5, 2),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "tax_amount",
                sa.Numeric(12, 2),
                server_default=sa.text("0"),
                nullable=False,
            )
        )

    with op.batch_alter_table("purchase_items") as batch_op:
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "received_quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )
        batch_op.add_column(
            sa.Column(
                "unit",
                sa.String(length=10),
                server_default=sa.text("'UNIDAD'"),
                nullable=False,
            )
        )

    with op.batch_alter_table("order_items") as batch_op:
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "fulfilled_quantity",
            existing_type=sa.Integer(),
            type_=sa.Numeric(14, 6),
            existing_nullable=False,
        )
        batch_op.add_column(
            sa.Column(
                "unit",
                sa.String(length=10),
                server_default=sa.text("'UNIDAD'"),
                nullable=False,
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    fractional_columns = [
        ("products", "quantity"),
        ("inventory_movements", "quantity"),
        ("sale_items", "quantity"),
        ("purchase_items", "quantity"),
        ("purchase_items", "received_quantity"),
        ("order_items", "quantity"),
        ("order_items", "fulfilled_quantity"),
    ]
    has_fractional_quantities = any(
        bind.execute(
            sa.text(
                f"SELECT COUNT(*) FROM {table} "
                f"WHERE {column} != CAST({column} AS INTEGER)"
            )
        ).scalar_one()
        for table, column in fractional_columns
    )
    if has_fractional_quantities:
        raise RuntimeError("Cannot restore integer quantities while fractional stock exists.")

    with op.batch_alter_table("order_items") as batch_op:
        batch_op.drop_column("unit")
        batch_op.alter_column(
            "fulfilled_quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    with op.batch_alter_table("purchase_items") as batch_op:
        batch_op.drop_column("unit")
        batch_op.alter_column(
            "received_quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    with op.batch_alter_table("sale_items") as batch_op:
        batch_op.drop_column("tax_amount")
        batch_op.drop_column("tax_rate")
        batch_op.drop_column("unit")
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    with op.batch_alter_table("inventory_movements") as batch_op:
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    with op.batch_alter_table("products") as batch_op:
        batch_op.drop_column("vat_rate")
        batch_op.drop_column("sale_price_per_lb")
        batch_op.drop_column("sale_price_per_kg")
        batch_op.drop_column("unit_type")
        batch_op.alter_column(
            "quantity",
            existing_type=sa.Numeric(14, 6),
            type_=sa.Integer(),
            existing_nullable=False,
        )
