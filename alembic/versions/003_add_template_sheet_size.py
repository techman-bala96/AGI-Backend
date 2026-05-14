"""Add sheet_size to templates

Revision ID: 003_template_sheet_size
Revises: 002_album_size
Create Date: Add sheet_size column for template physical size (e.g. 8x10 inches)

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "003_template_sheet_size"
down_revision: Union[str, None] = "002_album_size"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("templates", sa.Column("sheet_size", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("templates", "sheet_size")
