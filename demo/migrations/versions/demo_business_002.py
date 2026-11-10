"""Product dimension, order line items and channel/refund reason.

Adds a real product dimension so product-level analysis is possible. Existing
orders/refunds columns stay unchanged for backward compatibility.
"""
import sqlalchemy as sa
from alembic import op

revision = "demo_business_002"
down_revision = "demo_business_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("sku", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category", sa.String(80), nullable=False),
        sa.Column("brand", sa.String(60), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("launched_on", sa.Date(), nullable=False),
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.BigInteger(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("product_id", sa.BigInteger(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
    )
    op.create_index("ix_order_items_order", "order_items", ["order_id"])
    op.create_index("ix_order_items_product", "order_items", ["product_id"])
    op.add_column(
        "orders",
        sa.Column("channel", sa.String(20), nullable=False, server_default="官网商城"),
    )
    op.create_index("ix_orders_ordered_at", "orders", ["ordered_at"])
    op.add_column(
        "refunds",
        sa.Column("reason", sa.String(40), nullable=False, server_default="其他"),
    )


def downgrade() -> None:
    op.drop_column("refunds", "reason")
    op.drop_index("ix_orders_ordered_at", table_name="orders")
    op.drop_column("orders", "channel")
    op.drop_index("ix_order_items_product", table_name="order_items")
    op.drop_index("ix_order_items_order", table_name="order_items")
    op.drop_table("order_items")
    op.drop_table("products")
