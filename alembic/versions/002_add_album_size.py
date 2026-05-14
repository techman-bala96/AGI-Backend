"""Add album_size to albums

Revision ID: 002_album_size
Revises: 001_initial
Create Date: Add album_size column for standard sizes (e.g. 8x10 inches)

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "002_album_size"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("albums", sa.Column("album_size", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("albums", "album_size")
