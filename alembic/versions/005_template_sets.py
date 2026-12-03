"""Admin template sets

Revision ID: 005_template_sets
Revises: 004_role_packs_slot_brief
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005_template_sets"
down_revision: Union[str, None] = "004_role_packs_slot_brief"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "template_sets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("event_slug", sa.String(), nullable=False),
        sa.Column("look", sa.String(), nullable=False),
        sa.Column("orientation", sa.String(), nullable=False),
        sa.Column("sheet_size", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_template_sets_event_slug", "template_sets", ["event_slug"])
    op.create_index("ix_template_sets_look", "template_sets", ["look"])
    op.create_index("ix_template_sets_orientation", "template_sets", ["orientation"])
    op.create_index("ix_template_sets_sheet_size", "template_sets", ["sheet_size"])
    op.create_index("ix_template_sets_status", "template_sets", ["status"])

    op.create_table(
        "template_set_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("set_id", sa.Integer(), sa.ForeignKey("template_sets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("problems", sa.JSON(), nullable=True),
        sa.Column("psd_path", sa.Text(), nullable=True),
        sa.Column("thumbnail_path", sa.Text(), nullable=True),
        sa.Column("blueprint", sa.JSON(), nullable=True),
        sa.Column("canvas_width", sa.Integer(), nullable=True),
        sa.Column("canvas_height", sa.Integer(), nullable=True),
        sa.Column("dpi", sa.Integer(), nullable=True),
        sa.Column("slot_count", sa.Integer(), nullable=True),
    )
    op.create_index("ix_template_set_files_set_id", "template_set_files", ["set_id"])

    op.add_column("albums", sa.Column("template_set_id", sa.Integer(), sa.ForeignKey("template_sets.id"), nullable=True))
    op.add_column("albums", sa.Column("style_family", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("albums", "style_family")
    op.drop_column("albums", "template_set_id")
    op.drop_table("template_set_files")
    op.drop_table("template_sets")
