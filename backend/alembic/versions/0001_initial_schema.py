"""Initial schema (mirrors backend/schema.sql).

Revision ID: 0001
Revises:
Create Date: 2026-12-25
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The full DDL lives in backend/schema.sql and is applied verbatim by the
    # postgres init hook. This stub keeps `alembic upgrade head` a safe no-op
    # on a database already provisioned from schema.sql; for a bare database
    # run: psql $DATABASE_URL -f backend/schema.sql, then stamp 0001.
    op.execute("SELECT 1")


def downgrade() -> None:
    op.execute("SELECT 1")
