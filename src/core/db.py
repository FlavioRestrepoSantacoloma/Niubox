"""SQLAlchemy models for NIUBOX Intel."""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    create_engine,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker

from src.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "sources"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    source_type = Column(String(50), nullable=False)  # "media" or "regulatory"
    url = Column(Text)
    enabled = Column(Boolean, default=True)
    adapter_name = Column(String(100))
    last_cursor = Column(Text)  # last-seen pointer (message ID, doc hash, etc.)
    last_successful_run = Column(DateTime(timezone=True))
    consecutive_failures = Column(Integer, default=0)
    config_json = Column(JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    items = relationship("Item", back_populates="source")


class Item(Base):
    __tablename__ = "items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(Integer, ForeignKey("sources.id"), nullable=False)
    external_id = Column(String(512))  # source-specific ID or hash
    url = Column(Text, nullable=False)
    canonical_url = Column(Text)
    url_hash = Column(String(64), index=True)  # SHA-256 of canonical URL
    title = Column(Text)
    published_at = Column(DateTime(timezone=True))
    fetched_at = Column(DateTime(timezone=True), server_default=func.now())
    doc_type = Column(String(100))
    issuing_entity = Column(String(255))
    raw_text = Column(Text)
    text_snippet = Column(Text)  # first ~2000 chars for LLM
    embedding = Column(ARRAY(Float))  # vector for dedupe
    relevance = Column(String(20))  # relevant / maybe / not_relevant
    confidence = Column(Float)
    reasons = Column(JSONB, default=list)
    matched_topics = Column(JSONB, default=list)
    matched_entities = Column(JSONB, default=list)
    headline = Column(Text)
    summary_bullets = Column(JSONB, default=list)
    why_it_matters = Column(Text)
    tags = Column(JSONB, default=list)
    entities = Column(JSONB, default=list)
    geography = Column(JSONB, default=list)
    effective_date = Column(String(10))  # YYYY-MM-DD or null
    cluster_id = Column(Integer, ForeignKey("clusters.id"))
    is_new = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    source = relationship("Source", back_populates="items")
    cluster = relationship("Cluster", back_populates="items")

    __table_args__ = (
        Index("ix_items_url_hash", "url_hash"),
        Index("ix_items_source_published", "source_id", "published_at"),
    )


class Cluster(Base):
    __tablename__ = "clusters"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cluster_type = Column(String(50), nullable=False)  # "media" or "regulatory"
    representative_item_id = Column(Integer)
    headline = Column(Text)
    summary_bullets = Column(JSONB, default=list)
    why_it_matters = Column(Text)
    tags = Column(JSONB, default=list)
    entities = Column(JSONB, default=list)
    relevance = Column(String(20))
    confidence = Column(Float)
    is_new = Column(Boolean, default=True)
    first_seen = Column(DateTime(timezone=True), server_default=func.now())
    last_updated = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    items = relationship("Item", back_populates="cluster")


class ClusterItem(Base):
    """Explicit join table (kept for query convenience even though Item has cluster_id)."""
    __tablename__ = "cluster_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cluster_id = Column(Integer, ForeignKey("clusters.id"), nullable=False)
    item_id = Column(Integer, ForeignKey("items.id"), nullable=False)
    added_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_cluster_items_cluster", "cluster_id"),
        Index("ix_cluster_items_item", "item_id"),
    )


class Run(Base):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    pipeline = Column(String(50), nullable=False)  # "media" or "regulatory"
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True))
    status = Column(String(20), default="running")  # running / success / failed
    items_fetched = Column(Integer, default=0)
    items_new = Column(Integer, default=0)
    items_already_processed = Column(Integer, default=0)
    items_relevant = Column(Integer, default=0)
    llm_skipped = Column(Boolean, default=False)  # True when 0 new items → no LLM calls
    api_calls = Column(Integer, default=0)  # Total OpenAI API calls this run
    estimated_cost_usd = Column(Float, default=0.0)  # Estimated $ cost for this run
    errors = Column(JSONB, default=list)
    log = Column(Text)


class Digest(Base):
    __tablename__ = "digests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    digest_type = Column(String(50), nullable=False)  # "media" / "regulatory" / "daily_recap"
    sent_at = Column(DateTime(timezone=True), server_default=func.now())
    recipients = Column(JSONB, default=list)
    cluster_ids = Column(JSONB, default=list)
    item_count = Column(Integer, default=0)
    status = Column(String(20), default="sent")


class FeedbackLabel(Base):
    __tablename__ = "feedback_labels"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_id = Column(Integer, ForeignKey("items.id"))
    cluster_id = Column(Integer, ForeignKey("clusters.id"))
    label = Column(String(20), nullable=False)  # "relevant" or "not_relevant"
    submitted_by = Column(String(255))
    submitted_at = Column(DateTime(timezone=True), server_default=func.now())
    used_in_prompt = Column(Boolean, default=False)

    __table_args__ = (
        Index("ix_feedback_labels_item", "item_id"),
    )


# ── Engine / session factory ────────────────────────────────

_engine = None
_SessionFactory = None


def get_engine():
    global _engine
    if _engine is None:
        db_url = settings.database.url
        if not db_url:
            raise RuntimeError("DATABASE_URL is not configured")
        _engine = create_engine(db_url, pool_pre_ping=True, pool_size=5, max_overflow=10)
    return _engine


def get_session() -> Session:
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(bind=get_engine())
    return _SessionFactory()
