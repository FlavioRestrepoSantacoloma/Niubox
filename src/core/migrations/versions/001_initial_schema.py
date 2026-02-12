"""Initial schema – all tables for NIUBOX Intel.

Revision ID: 001_initial
Revises: None
Create Date: 2026-01-15
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Sources
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(255), nullable=False, unique=True),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("url", sa.Text),
        sa.Column("enabled", sa.Boolean, default=True),
        sa.Column("adapter_name", sa.String(100)),
        sa.Column("last_cursor", sa.Text),
        sa.Column("last_successful_run", sa.DateTime(timezone=True)),
        sa.Column("consecutive_failures", sa.Integer, default=0),
        sa.Column("config_json", JSONB, default=dict),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # Clusters
    op.create_table(
        "clusters",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("cluster_type", sa.String(50), nullable=False),
        sa.Column("representative_item_id", sa.Integer),
        sa.Column("headline", sa.Text),
        sa.Column("summary_bullets", JSONB, default=list),
        sa.Column("why_it_matters", sa.Text),
        sa.Column("tags", JSONB, default=list),
        sa.Column("entities", JSONB, default=list),
        sa.Column("relevance", sa.String(20)),
        sa.Column("confidence", sa.Float),
        sa.Column("is_new", sa.Boolean, default=True),
        sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("last_updated", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # Items
    op.create_table(
        "items",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("external_id", sa.String(512)),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("canonical_url", sa.Text),
        sa.Column("url_hash", sa.String(64)),
        sa.Column("title", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("doc_type", sa.String(100)),
        sa.Column("issuing_entity", sa.String(255)),
        sa.Column("raw_text", sa.Text),
        sa.Column("text_snippet", sa.Text),
        sa.Column("embedding", ARRAY(sa.Float)),
        sa.Column("relevance", sa.String(20)),
        sa.Column("confidence", sa.Float),
        sa.Column("reasons", JSONB, default=list),
        sa.Column("matched_topics", JSONB, default=list),
        sa.Column("matched_entities", JSONB, default=list),
        sa.Column("headline", sa.Text),
        sa.Column("summary_bullets", JSONB, default=list),
        sa.Column("why_it_matters", sa.Text),
        sa.Column("tags", JSONB, default=list),
        sa.Column("entities", JSONB, default=list),
        sa.Column("geography", JSONB, default=list),
        sa.Column("effective_date", sa.String(10)),
        sa.Column("cluster_id", sa.Integer, sa.ForeignKey("clusters.id")),
        sa.Column("is_new", sa.Boolean, default=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_items_url_hash", "items", ["url_hash"])
    op.create_index("ix_items_source_published", "items", ["source_id", "published_at"])

    # Cluster Items (join table)
    op.create_table(
        "cluster_items",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("cluster_id", sa.Integer, sa.ForeignKey("clusters.id"), nullable=False),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id"), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_cluster_items_cluster", "cluster_items", ["cluster_id"])
    op.create_index("ix_cluster_items_item", "cluster_items", ["item_id"])

    # Runs
    op.create_table(
        "runs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("pipeline", sa.String(50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), default="running"),
        sa.Column("items_fetched", sa.Integer, default=0),
        sa.Column("items_new", sa.Integer, default=0),
        sa.Column("items_relevant", sa.Integer, default=0),
        sa.Column("errors", JSONB, default=list),
        sa.Column("log", sa.Text),
    )

    # Digests
    op.create_table(
        "digests",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("digest_type", sa.String(50), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("recipients", JSONB, default=list),
        sa.Column("cluster_ids", JSONB, default=list),
        sa.Column("item_count", sa.Integer, default=0),
        sa.Column("status", sa.String(20), default="sent"),
    )

    # Feedback Labels
    op.create_table(
        "feedback_labels",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.Integer, sa.ForeignKey("items.id")),
        sa.Column("cluster_id", sa.Integer, sa.ForeignKey("clusters.id")),
        sa.Column("label", sa.String(20), nullable=False),
        sa.Column("submitted_by", sa.String(255)),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("used_in_prompt", sa.Boolean, default=False),
    )
    op.create_index("ix_feedback_labels_item", "feedback_labels", ["item_id"])


def downgrade() -> None:
    op.drop_table("feedback_labels")
    op.drop_table("digests")
    op.drop_table("runs")
    op.drop_table("cluster_items")
    op.drop_table("items")
    op.drop_table("clusters")
    op.drop_table("sources")
