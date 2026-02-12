"""Regulatory Monitoring Pipeline: multiple Colombian government sources → dedupe → classify → summarize → digest."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import desc

from src.adapters.registry import get_enabled_adapters
from src.core.config import settings
from src.core.db import (
    Cluster,
    ClusterItem,
    Digest,
    FeedbackLabel,
    Item,
    Run,
    Source,
    get_session,
)
from src.core.dedupe import deduplicate_items
from src.core.export import build_regulatory_json, upload_to_storage
from src.core.extract import extract_html, extract_pdf, passes_freshness_check
from src.core.fetch import canonicalize_url, fetch_pdf, fetch_url, url_hash
from src.core.llm_openai import classify, get_embedding, summarize
from src.core.notifiers import send_admin_alert, send_digest

logger = logging.getLogger(__name__)


def run_regulatory_pipeline(send_email: bool = True) -> dict:
    """Execute the full regulatory monitoring pipeline."""
    session = get_session()
    run = Run(pipeline="regulatory", status="running")
    session.add(run)
    session.commit()

    stats = {"fetched": 0, "new": 0, "relevant": 0, "errors": [], "source_failures": []}

    try:
        adapters = get_enabled_adapters()
        logger.info("Running %d enabled adapters", len(adapters))

        all_raw_docs = []

        for adapter in adapters:
            try:
                # Ensure source record exists
                source = session.query(Source).filter_by(name=adapter.name).first()
                if not source:
                    source = Source(
                        name=adapter.name,
                        source_type="regulatory",
                        url=", ".join(adapter.get_urls()),
                        adapter_name=adapter.name,
                        enabled=adapter.enabled,
                    )
                    session.add(source)
                    session.commit()

                logger.info("Running adapter: %s", adapter.name)
                docs = adapter.fetch_documents()
                logger.info("Adapter %s returned %d documents", adapter.name, len(docs))

                for doc in docs:
                    doc.metadata["source_id"] = source.id
                    all_raw_docs.append(doc)

                # Update source health
                source.last_successful_run = datetime.now(timezone.utc)
                source.consecutive_failures = 0
                session.commit()

            except Exception as e:
                logger.warning("Adapter %s failed: %s", adapter.name, e)
                stats["errors"].append(f"{adapter.name}: {str(e)[:200]}")
                stats["source_failures"].append(adapter.name)

                # Track failure
                source = session.query(Source).filter_by(name=adapter.name).first()
                if source:
                    source.consecutive_failures = (source.consecutive_failures or 0) + 1
                    session.commit()

        stats["fetched"] = len(all_raw_docs)
        logger.info("Total raw documents from all adapters: %d", len(all_raw_docs))

        # Process each document: fetch full text, freshness check, canonicalize
        new_items_data: list[dict] = []
        for doc in all_raw_docs:
            try:
                canonical = canonicalize_url(doc.url)
                uhash = url_hash(canonical)

                # Skip if already in DB
                existing = session.query(Item).filter_by(url_hash=uhash).first()
                if existing:
                    continue

                # Fetch full text if not already provided
                text = doc.text
                snippet = doc.snippet
                if not text:
                    text, snippet = _fetch_document_text(doc.url)

                # Freshness check
                if not passes_freshness_check(doc.published_at, doc.url, settings.freshness.min_date):
                    logger.debug("Skipped (freshness): %s", doc.url)
                    continue

                # Get embedding for dedupe
                text_for_embed = f"{doc.title} {snippet}"
                embedding = get_embedding(text_for_embed)

                new_items_data.append({
                    "url": doc.url,
                    "canonical_url": canonical,
                    "url_hash": uhash,
                    "title": doc.title,
                    "text": text,
                    "snippet": snippet,
                    "published_at": doc.published_at,
                    "doc_type": doc.doc_type,
                    "issuing_entity": doc.issuing_entity,
                    "source_name": doc.source_name,
                    "source_id": doc.metadata.get("source_id"),
                    "embedding": embedding,
                    "entities": [],
                    "external_id": doc.external_id,
                })
            except Exception as e:
                logger.warning("Error processing doc %s: %s", doc.url, e)
                stats["errors"].append(str(e)[:200])

        # Load existing for dedupe
        existing_items = _load_existing_items(session)

        # Deduplicate
        deduped = deduplicate_items(new_items_data, existing_items, cluster_type="regulatory")
        stats["new"] = len(deduped)
        logger.info("After dedupe: %d new items", len(deduped))

        # Get feedback for few-shot
        feedback = _get_recent_feedback(session)

        # Classify and summarize
        new_cluster_ids: list[int] = []
        for item_data in deduped:
            try:
                cls_result = classify(
                    title=item_data["title"],
                    text=item_data["snippet"],
                    source=item_data.get("source_name", ""),
                    doc_type=item_data.get("doc_type", ""),
                    date=str(item_data.get("published_at", "")),
                    issuing_entity=item_data.get("issuing_entity", ""),
                    feedback_labels=feedback,
                )

                # Create or join cluster
                cluster_id = item_data.get("cluster_id")
                if cluster_id is None:
                    cluster = Cluster(
                        cluster_type="regulatory",
                        relevance=cls_result.relevance,
                        confidence=cls_result.confidence,
                        is_new=True,
                    )
                    session.add(cluster)
                    session.flush()
                    cluster_id = cluster.id
                    new_cluster_ids.append(cluster_id)

                item = Item(
                    source_id=item_data.get("source_id"),
                    external_id=item_data.get("external_id", ""),
                    url=item_data["url"],
                    canonical_url=item_data["canonical_url"],
                    url_hash=item_data["url_hash"],
                    title=item_data["title"],
                    published_at=item_data.get("published_at"),
                    doc_type=item_data.get("doc_type"),
                    issuing_entity=item_data.get("issuing_entity"),
                    raw_text=item_data["text"],
                    text_snippet=item_data["snippet"],
                    embedding=item_data.get("embedding"),
                    relevance=cls_result.relevance,
                    confidence=cls_result.confidence,
                    reasons=cls_result.reasons,
                    matched_topics=cls_result.matched_topics,
                    matched_entities=cls_result.matched_entities,
                    cluster_id=cluster_id,
                    is_new=True,
                )
                session.add(item)
                session.flush()

                ci = ClusterItem(cluster_id=cluster_id, item_id=item.id)
                session.add(ci)

                if cls_result.relevance in ("relevant", "maybe"):
                    stats["relevant"] += 1
                    sum_result = summarize(
                        title=item_data["title"],
                        text=item_data["text"],
                        source=item_data.get("source_name", ""),
                        doc_type=item_data.get("doc_type", ""),
                        date=str(item_data.get("published_at", "")),
                        issuing_entity=item_data.get("issuing_entity", ""),
                    )
                    item.headline = sum_result.headline
                    item.summary_bullets = sum_result.summary_bullets
                    item.why_it_matters = sum_result.why_it_matters
                    item.tags = sum_result.tags
                    item.entities = sum_result.entities
                    item.geography = sum_result.geography
                    item.effective_date = sum_result.effective_date

                    cluster_obj = session.query(Cluster).get(cluster_id)
                    if cluster_obj and not cluster_obj.headline:
                        cluster_obj.headline = sum_result.headline
                        cluster_obj.summary_bullets = sum_result.summary_bullets
                        cluster_obj.why_it_matters = sum_result.why_it_matters
                        cluster_obj.tags = sum_result.tags
                        cluster_obj.entities = sum_result.entities
                        cluster_obj.representative_item_id = item.id

            except Exception as e:
                logger.warning("Error classifying/summarizing: %s", e)
                stats["errors"].append(str(e)[:200])

        session.commit()

        # Export JSON
        _export_regulatory_json(session)

        # Send digest
        if send_email and (stats["relevant"] > 0 or settings.notifications.send_empty_digest):
            _send_regulatory_digest(session, new_cluster_ids)

        # Send admin alert for source failures
        if stats["source_failures"]:
            _send_source_failure_alert(stats["source_failures"])

        # Finalize run
        run.status = "success"
        run.items_fetched = stats["fetched"]
        run.items_new = stats["new"]
        run.items_relevant = stats["relevant"]
        run.errors = stats["errors"]
        run.finished_at = datetime.now(timezone.utc)
        session.commit()

    except Exception as e:
        logger.exception("Regulatory pipeline failed")
        run.status = "failed"
        run.errors = [str(e)]
        run.finished_at = datetime.now(timezone.utc)
        session.commit()
        raise
    finally:
        session.close()

    logger.info("Regulatory pipeline complete: %s", stats)
    return stats


def _fetch_document_text(url: str) -> tuple[str, str]:
    """Fetch and extract text from a document URL (HTML or PDF)."""
    if url.lower().endswith(".pdf"):
        pdf_bytes = fetch_pdf(url)
        result = extract_pdf(pdf_bytes)
        return result["text"], result["snippet"]
    else:
        resp = fetch_url(url)
        result = extract_html(resp.text, url=url)
        return result["text"], result["snippet"]


def _load_existing_items(session) -> list[dict]:
    items = (
        session.query(Item)
        .join(Cluster)
        .filter(Cluster.cluster_type == "regulatory")
        .order_by(desc(Item.created_at))
        .limit(500)
        .all()
    )
    return [
        {
            "url_hash": it.url_hash,
            "canonical_url": it.canonical_url,
            "title": it.title,
            "embedding": it.embedding,
            "published_at": it.published_at,
            "entities": it.entities or [],
            "cluster_id": it.cluster_id,
        }
        for it in items
    ]


def _get_recent_feedback(session) -> list[dict]:
    labels = (
        session.query(FeedbackLabel, Item)
        .join(Item, FeedbackLabel.item_id == Item.id)
        .order_by(desc(FeedbackLabel.submitted_at))
        .limit(10)
        .all()
    )
    return [{"title": item.title or "", "label": fb.label} for fb, item in labels]


def _export_regulatory_json(session) -> None:
    clusters = session.query(Cluster).filter_by(cluster_type="regulatory").all()
    items = session.query(Item).join(Cluster).filter(Cluster.cluster_type == "regulatory").all()

    clusters_data = [
        {
            "id": c.id, "headline": c.headline, "summary_bullets": c.summary_bullets,
            "why_it_matters": c.why_it_matters, "tags": c.tags, "entities": c.entities,
            "relevance": c.relevance, "confidence": c.confidence, "is_new": c.is_new,
        }
        for c in clusters
    ]
    items_data = [
        {
            "id": i.id, "url": i.url, "title": i.title,
            "source": i.source.name if i.source else i.issuing_entity or "",
            "doc_type": i.doc_type or "", "published_at": i.published_at,
            "fetched_at": i.fetched_at, "cluster_id": i.cluster_id, "is_new": i.is_new,
        }
        for i in items
    ]

    json_str = build_regulatory_json(clusters_data, items_data)
    upload_to_storage("regulatory.json", json_str)


def _send_regulatory_digest(session, new_cluster_ids: list[int]) -> None:
    if not new_cluster_ids:
        return

    clusters = session.query(Cluster).filter(Cluster.id.in_(new_cluster_ids)).all()
    relevant, maybe = [], []

    for c in clusters:
        items = session.query(Item).filter_by(cluster_id=c.id).all()
        sources_list = list({it.issuing_entity or it.source.name for it in items if it.source or it.issuing_entity})
        rep_item = items[0] if items else None
        entry = {
            "headline": c.headline or (rep_item.title if rep_item else ""),
            "title": rep_item.title if rep_item else "",
            "url": rep_item.url if rep_item else "",
            "sources_display": ", ".join(sources_list),
            "doc_type": rep_item.doc_type if rep_item else "",
            "date_display": str(rep_item.published_at)[:10] if rep_item and rep_item.published_at else "",
            "tags": c.tags or [],
            "summary_bullets": c.summary_bullets or [],
            "why_it_matters": c.why_it_matters or "",
        }
        if c.relevance == "relevant":
            relevant.append(entry)
        elif c.relevance == "maybe":
            maybe.append(entry)

    if relevant or maybe:
        sent = send_digest("regulatory", relevant, maybe)
        if sent:
            digest = Digest(
                digest_type="regulatory",
                recipients=settings.notifications.regulatory_recipients,
                cluster_ids=new_cluster_ids,
                item_count=len(relevant) + len(maybe),
            )
            session.add(digest)
            session.commit()


def _send_source_failure_alert(failed_sources: list[str]) -> None:
    body = "The following regulatory sources failed during the latest run:\n\n"
    for src in failed_sources:
        body += f"  - {src}\n"
    body += "\nPlease check adapter health and connectivity."
    send_admin_alert("Source failures detected", body)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    run_regulatory_pipeline()
