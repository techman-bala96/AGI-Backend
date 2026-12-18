"""Secure test hosting: sign-in sessions, activity log, security alerts.

Also joins the two 005 heads so `alembic upgrade head` has one target.

Revision ID: 006_secure_test_hosting
Revises: 005_studio_film_uploads, 005_template_sets
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "006_secure_test_hosting"
down_revision: Union[str, Sequence[str], None] = ("005_studio_film_uploads", "005_template_sets")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def _device_cols():
    return [
        sa.Column("ip", sa.String(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("browser", sa.String(), nullable=True),
        sa.Column("os", sa.String(), nullable=True),
        sa.Column("device_type", sa.String(), nullable=True),
        sa.Column("screen", sa.String(), nullable=True),
        sa.Column("timezone", sa.String(), nullable=True),
        sa.Column("language", sa.String(), nullable=True),
        sa.Column("country", sa.String(), nullable=True),
        sa.Column("city", sa.String(), nullable=True),
        sa.Column("network_flag", sa.String(), nullable=True),
    ]


def upgrade() -> None:
    if not _has("auth_sessions"):
        op.create_table(
            "auth_sessions",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("email", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_reason", sa.String(), nullable=True),
            sa.Column("fingerprint_hash", sa.String(128), nullable=True),
            sa.Column("ua_hash", sa.String(128), nullable=True),
            *_device_cols(),
        )
        op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
        op.create_index("ix_auth_sessions_email", "auth_sessions", ["email"])
        op.create_index("ix_auth_sessions_created_at", "auth_sessions", ["created_at"])
    if not _has("audit_events"):
        op.create_table(
            "audit_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("category", sa.String(), nullable=True),
            sa.Column("event", sa.String(), nullable=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("email", sa.String(), nullable=True),
            sa.Column("session_id", sa.String(64), nullable=True),
            sa.Column("path", sa.Text(), nullable=True),
            sa.Column("method", sa.String(), nullable=True),
            sa.Column("status_code", sa.Integer(), nullable=True),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("referrer", sa.Text(), nullable=True),
            sa.Column("detail", sa.JSON(), nullable=True),
            *_device_cols(),
        )
        for col in ("created_at", "category", "event", "user_id", "email", "session_id"):
            op.create_index(f"ix_audit_events_{col}", "audit_events", [col])
    if not _has("security_alerts"):
        op.create_table(
            "security_alerts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
            sa.Column("kind", sa.String(), nullable=True),
            sa.Column("severity", sa.String(), nullable=True),
            sa.Column("email", sa.String(), nullable=True),
            sa.Column("ip", sa.String(), nullable=True),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("detail", sa.JSON(), nullable=True),
            sa.Column("notified", sa.String(), nullable=True),
        )
        op.create_index("ix_security_alerts_created_at", "security_alerts", ["created_at"])
        op.create_index("ix_security_alerts_kind", "security_alerts", ["kind"])


def downgrade() -> None:
    for table in ("security_alerts", "audit_events", "auth_sessions"):
        if _has(table):
            op.drop_table(table)
