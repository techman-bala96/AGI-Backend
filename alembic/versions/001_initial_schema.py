"""Initial schema: vector extension + all tables

Revision ID: 001_initial
Revises:
Create Date: Initial

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    # Try to enable pgvector in a savepoint so failure doesn't abort the migration transaction
    use_vector = False
    op.execute(text("SAVEPOINT before_vector_ext"))
    try:
        op.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        use_vector = True
        op.execute(text("RELEASE SAVEPOINT before_vector_ext"))
    except Exception:
        op.execute(text("ROLLBACK TO SAVEPOINT before_vector_ext"))
    if use_vector:
        try:
            from pgvector.sqlalchemy import Vector
            vec_512, vec_1280 = Vector(512), Vector(1280)
        except ImportError:
            vec_512 = vec_1280 = sa.ARRAY(sa.REAL)
    else:
        vec_512 = vec_1280 = sa.ARRAY(sa.REAL)

    _create_tables(op, sa, vec_512, vec_1280)


def _create_tables(op, sa, vec_512, vec_1280):

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("email", sa.String(), nullable=True),
        sa.Column("hashed_password", sa.String(), nullable=True),
        sa.Column("role", sa.String(), nullable=True),
        sa.Column("full_name", sa.String(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "event_types",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("slug", sa.String(), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_event_types_name"), "event_types", ["name"], unique=True)
    op.create_index(op.f("ix_event_types_slug"), "event_types", ["slug"], unique=True)

    op.create_table(
        "templates",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_type_id", sa.Integer(), nullable=True),
        sa.Column("orientation", sa.String(), nullable=True),
        sa.Column("min_sheets", sa.Integer(), nullable=True),
        sa.Column("max_sheets", sa.Integer(), nullable=True),
        sa.Column("preview_image_url", sa.String(), nullable=True),
        sa.Column("template_json", sa.JSON(), nullable=True),
        sa.Column("version", sa.String(), nullable=True),
        sa.Column("owner_id", sa.Integer(), nullable=True),
        sa.Column("is_public", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["event_type_id"], ["event_types.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "albums",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("event_type_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("orientation", sa.String(), nullable=True),
        sa.Column("bit_depth", sa.Integer(), nullable=True),
        sa.Column("sheet_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("template_id", sa.Integer(), nullable=True),
        sa.Column("background_config", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["event_type_id"], ["event_types.id"]),
        sa.ForeignKeyConstraint(["template_id"], ["templates.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "template_sheets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=True),
        sa.Column("sheet_index", sa.Integer(), nullable=True),
        sa.Column("layout_json", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["template_id"], ["templates.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "images",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("storage_path", sa.String(), nullable=True),
        sa.Column("preview_url", sa.String(), nullable=True),
        sa.Column("filename", sa.String(), nullable=True),
        sa.Column("exif", sa.JSON(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("aspect_ratio", sa.Float(), nullable=True),
        sa.Column("resolution", sa.JSON(), nullable=True),
        sa.Column("technical_metadata", sa.JSON(), nullable=True),
        sa.Column("scene_embedding", vec_1280, nullable=True),
        sa.Column("quality_score", sa.Float(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("cull_status", sa.String(), nullable=True),
        sa.Column("cluster_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["album_id"], ["albums.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "sheets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=True),
        sa.Column("order", sa.Integer(), nullable=True),
        sa.Column("layout_json", sa.JSON(), nullable=True),
        sa.Column("background_rgb", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["album_id"], ["albums.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "identity_registrations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=True),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("face_embeddings_avg", vec_512, nullable=True),
        sa.Column("sample_image_ids", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["album_id"], ["albums.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "render_jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("output_pdf_url", sa.String(), nullable=True),
        sa.Column("output_tiff_urls", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["album_id"], ["albums.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "slots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("sheet_id", sa.Integer(), nullable=True),
        sa.Column("slot_id_in_layout", sa.String(), nullable=True),
        sa.Column("x_pct", sa.Float(), nullable=True),
        sa.Column("y_pct", sa.Float(), nullable=True),
        sa.Column("width_pct", sa.Float(), nullable=True),
        sa.Column("height_pct", sa.Float(), nullable=True),
        sa.Column("z_index", sa.Integer(), nullable=True),
        sa.Column("instructions", sa.JSON(), nullable=True),
        sa.Column("image_id", sa.Integer(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("edit_params", sa.JSON(), nullable=True),
        sa.Column("crop_data", sa.JSON(), nullable=True),
        sa.Column("rotation", sa.Float(), nullable=True),
        sa.Column("filter_data", sa.JSON(), nullable=True),
        sa.Column("freehand_path", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["image_id"], ["images.id"]),
        sa.ForeignKeyConstraint(["sheet_id"], ["sheets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "slot_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("template_sheet_id", sa.Integer(), nullable=True),
        sa.Column("slot_id", sa.Integer(), nullable=True),
        sa.Column("logic_json", sa.JSON(), nullable=True),
        sa.Column("must_include", sa.ARRAY(sa.Integer()), nullable=True),
        sa.Column("must_not_include", sa.ARRAY(sa.Integer()), nullable=True),
        sa.Column("min_faces", sa.Integer(), nullable=True),
        sa.Column("max_faces", sa.Integer(), nullable=True),
        sa.Column("min_quality_score", sa.Float(), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=True),
        sa.Column("pose_type", sa.String(), nullable=True),
        sa.Column("required_objects", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["slot_id"], ["slots.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "faces",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=True),
        sa.Column("bounding_box", sa.JSON(), nullable=True),
        sa.Column("embedding", vec_512, nullable=True),
        sa.Column("smile_score", sa.Float(), nullable=True),
        sa.Column("eye_open_score", sa.Float(), nullable=True),
        sa.Column("landmarks", sa.JSON(), nullable=True),
        sa.Column("pose", sa.JSON(), nullable=True),
        sa.Column("identity_id", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["identity_id"], ["identity_registrations.id"]),
        sa.ForeignKeyConstraint(["image_id"], ["images.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "objects",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("image_id", sa.Integer(), nullable=True),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("bounding_box", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["image_id"], ["images.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("objects")
    op.drop_table("faces")
    op.drop_table("slot_rules")
    op.drop_table("slots")
    op.drop_table("render_jobs")
    op.drop_table("identity_registrations")
    op.drop_table("sheets")
    op.drop_table("images")
    op.drop_table("template_sheets")
    op.drop_table("albums")
    op.drop_table("templates")
    op.drop_table("event_types")
    op.drop_table("users")
    op.execute(text("DROP EXTENSION IF EXISTS vector"))
