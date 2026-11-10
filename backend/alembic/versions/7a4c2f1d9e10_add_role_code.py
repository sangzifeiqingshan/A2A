"""add stable role code

Revision ID: 7a4c2f1d9e10
Revises: 5e0b915b80a9
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7a4c2f1d9e10"
down_revision: str | Sequence[str] | None = "5e0b915b80a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("roles", sa.Column("code", sa.String(length=64), nullable=True))
    roles = sa.table("roles", sa.column("id", sa.BigInteger()), sa.column("code", sa.String(64)))
    op.execute(
        roles.update()
        .where(roles.c.code.is_(None))
        .values(code=sa.func.concat("legacy-", roles.c.id))
    )
    op.alter_column("roles", "code", existing_type=sa.String(length=64), nullable=False)
    op.create_unique_constraint("uq_roles_code", "roles", ["code"])


def downgrade() -> None:
    op.drop_constraint("uq_roles_code", "roles", type_="unique")
    op.drop_column("roles", "code")
