"""Role packs, identity role fields, slot_brief rule columns

Revision ID: 004_role_packs_slot_brief
Revises: 003_template_sheet_size
Create Date: 2026-12-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "004_role_packs_slot_brief"
down_revision: Union[str, None] = "003_template_sheet_size"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("event_types", sa.Column("default_role_pack_slug", sa.String(), nullable=True))

    op.create_table(
        "role_packs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("version", sa.String(), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
    )
    op.create_index("ix_role_packs_slug", "role_packs", ["slug"], unique=True)
    op.create_index("ix_role_packs_id", "role_packs", ["id"])

    op.create_table(
        "role_pack_roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("role_pack_id", sa.Integer(), sa.ForeignKey("role_packs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("group_key", sa.String(), nullable=True),
        sa.Column("side", sa.String(), nullable=True),
        sa.Column("is_exclude_default", sa.Boolean(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=True),
        sa.Column("is_custom", sa.Boolean(), nullable=True),
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("albums.id"), nullable=True),
    )
    op.create_index("ix_role_pack_roles_role_pack_id", "role_pack_roles", ["role_pack_id"])
    op.create_index("ix_role_pack_roles_key", "role_pack_roles", ["key"])

    op.create_table(
        "album_role_packs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("albums.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_pack_id", sa.Integer(), sa.ForeignKey("role_packs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_album_role_packs_album_id", "album_role_packs", ["album_id"])
    op.create_index("ix_album_role_packs_role_pack_id", "album_role_packs", ["role_pack_id"])

    op.add_column("identity_registrations", sa.Column("role_key", sa.String(), nullable=True))
    op.add_column(
        "identity_registrations",
        sa.Column("role_pack_role_id", sa.Integer(), sa.ForeignKey("role_pack_roles.id"), nullable=True),
    )
    op.add_column("identity_registrations", sa.Column("group_key", sa.String(), nullable=True))
    op.add_column("identity_registrations", sa.Column("side", sa.String(), nullable=True))
    op.add_column(
        "identity_registrations",
        sa.Column("related_to_id", sa.Integer(), sa.ForeignKey("identity_registrations.id"), nullable=True),
    )
    op.add_column("identity_registrations", sa.Column("crop_previews", sa.JSON(), nullable=True))
    op.create_index("ix_identity_registrations_role_key", "identity_registrations", ["role_key"])

    op.add_column("slot_rules", sa.Column("must_include_roles", sa.JSON(), nullable=True))
    op.add_column("slot_rules", sa.Column("must_exclude_roles", sa.JSON(), nullable=True))
    op.add_column("slot_rules", sa.Column("scene_type", sa.String(), nullable=True))
    op.add_column("slot_rules", sa.Column("chapter", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("slot_rules", "chapter")
    op.drop_column("slot_rules", "scene_type")
    op.drop_column("slot_rules", "must_exclude_roles")
    op.drop_column("slot_rules", "must_include_roles")

    op.drop_index("ix_identity_registrations_role_key", table_name="identity_registrations")
    op.drop_column("identity_registrations", "crop_previews")
    op.drop_column("identity_registrations", "related_to_id")
    op.drop_column("identity_registrations", "side")
    op.drop_column("identity_registrations", "group_key")
    op.drop_column("identity_registrations", "role_pack_role_id")
    op.drop_column("identity_registrations", "role_key")

    op.drop_table("album_role_packs")
    op.drop_table("role_pack_roles")
    op.drop_table("role_packs")
    op.drop_column("event_types", "default_role_pack_slug")
