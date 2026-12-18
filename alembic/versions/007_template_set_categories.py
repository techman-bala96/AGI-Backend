"""Template sets carry event sub-categories, a visibility (global | private) and an owner.

Revision ID: 007_template_set_categories
Revises: 006_secure_test_hosting
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "007_template_set_categories"
down_revision: Union[str, Sequence[str], None] = "006_secure_test_hosting"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("template_sets")}
    if "categories" not in cols:
        op.add_column("template_sets", sa.Column("categories", sa.JSON(), nullable=True))
    if "visibility" not in cols:
        op.add_column("template_sets", sa.Column("visibility", sa.String(), nullable=False, server_default="global"))
        op.create_index("ix_template_sets_visibility", "template_sets", ["visibility"])
    if "owner_user_id" not in cols:
        op.add_column("template_sets", sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True))
        op.create_index("ix_template_sets_owner_user_id", "template_sets", ["owner_user_id"])


def downgrade() -> None:
    op.drop_index("ix_template_sets_owner_user_id", table_name="template_sets")
    op.drop_column("template_sets", "owner_user_id")
    op.drop_index("ix_template_sets_visibility", table_name="template_sets")
    op.drop_column("template_sets", "visibility")
    op.drop_column("template_sets", "categories")
