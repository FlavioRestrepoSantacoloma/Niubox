"""Add cost tracking columns to runs table.

Revision ID: 002_cost_tracking
Revises: 001_initial
Create Date: 2026-02-13
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002_cost_tracking"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("items_already_processed", sa.Integer, default=0))
    op.add_column("runs", sa.Column("llm_skipped", sa.Boolean, default=False))
    op.add_column("runs", sa.Column("api_calls", sa.Integer, default=0))
    op.add_column("runs", sa.Column("estimated_cost_usd", sa.Float, default=0.0))


def downgrade() -> None:
    op.drop_column("runs", "estimated_cost_usd")
    op.drop_column("runs", "api_calls")
    op.drop_column("runs", "llm_skipped")
    op.drop_column("runs", "items_already_processed")
