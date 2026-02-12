"""Media Monitoring Pipeline: Google Alerts → Gmail → dedupe → classify → summarize → digest."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import desc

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
from src.core.export import build_media_json, upload_to_storage
from src.core.extract import extract_html, passes_freshness_check
from src.core.fetch import canonicalize_url, fetch_url, url_hash
from src.core.gmail_client import fetch_alert_messages
from src.core.llm_openai import classify, get_embedding, summarize
from src.core.notifiers import send_digest

logger = logging.getLogger(__name__)


def run_media_pipeline(send_email: bool = True) -> dict:
    """Execute the full media monitoring pipeline.

    Returns a summary dict with counts.
    """
    session = get_session()
    run = Run(pipeline="media", status="running")
    session.add(run)
    session.commit()

    stats = {"fetched": 0, "new": 0, "relevant": 0, "errors": []}

    try:
        # Ensure source exists
        source = session.query(Source).filter_by(name="google_alerts_gmail").first()
        if not source:
            source = Source(
                name="google_alerts_gmail",
                source_type="media",
                url="gmail:niuboxalerts@gmail.com",
                adapter_name="gmail",
            )
            session.add(source)
            session.commit()

        # Get last cursor
        last_internal_date = int(source.last_cursor) if source.last_cursor else None

        # Fetch alert messages from Gmail
        messages = fetch_alert_messages(since_internal_date=last_internal_date)
        logger.info("Fetched %d alert messages", len(messages))

        # Collect all article URLs
        all_urls: list[dict] = []
        max_internal_date = last_internal_date or 0
        for msg in messages:
            max_internal_date = max(max_internal_date, msg["internal_date"])
            for article_url in msg["urls"]:
                all_urls.append({
                    "url": article_url,
                    "alert_subject": msg["subject"],
                    "alert_date": msg["internal_date"],
                })

        stats["fetched"] = len(all_urls)
        logger.info("Found %d article URLs across all alerts", len(all_urls))

        # Fetch and extract each article
        new_items_data: list[dict] = []
        for url_info in all_urls:
            try:
                raw_url = url_info["url"]
                canonical = canonicalize_url(raw_url)
                uhash = url_hash(canonical)

                # Skip if already in DB
                existing = session.query(Item).filter_by(url_hash=uhash).first()
                if existing:
                    continue

                # Fetch article
                resp = fetch_url(raw_url)
                extracted = extract_html(resp.text, url=raw_url)

                # Freshness check
                if not passes_freshness_check(
                    extracted.get("published_at"), raw_url, settings.freshness.min_date
                ):
                    logger.debug("Skipped (freshness): %s", raw_url)
                    continue

                # Get embedding
                text_for_embed = f"{extracted['title']} {extracted['snippet']}"
                embedding = get_embedding(text_for_embed)

                new_items_data.append({
                    "url": raw_url,
                    "canonical_url": canonical,
                    "url_hash": uhash,
                    "title": extracted["title"],
                    "text": extracted["text"],
                    "snippet": extracted["snippet"],
                    "published_at": extracted.get("published_at"),
                    "embedding": embedding,
                    "source_id": source.id,
                    "source_name": "Google Alerts",
                    "entities": [],
                })
            except Exception as e:
                logger.warning("Error processing URL %s: %s", url_info.get("url", "?"), e)
                stats["errors"].append(str(e)[:200])

        # Load existing items for dedupe
        existing_items = _load_existing_items(session, "media")

        # Deduplicate and cluster
        deduped = deduplicate_items(new_items_data, existing_items, cluster_type="media")
        stats["new"] = len(deduped)
        logger.info("After dedupe: %d new items", len(deduped))

        # Get feedback labels for few-shot
        feedback = _get_recent_feedback(session)

        # Process each new item: classify, summarize, store
        new_cluster_ids: list[int] = []
        for item_data in deduped:
            try:
                # Classify
                cls_result = classify(
                    title=item_data["title"],
                    text=item_data["snippet"],
                    source="Google Alerts",
                    date=str(item_data.get("published_at", "")),
                    feedback_labels=feedback,
                )

                # Create or join cluster
                cluster_id = item_data.get("cluster_id")
                if cluster_id is None:
                    # New cluster
                    cluster = Cluster(
                        cluster_type="media",
                        relevance=cls_result.relevance,
                        confidence=cls_result.confidence,
                        is_new=True,
                    )
                    session.add(cluster)
                    session.flush()
                    cluster_id = cluster.id
                    new_cluster_ids.append(cluster_id)

                # Create item
                item = Item(
                    source_id=source.id,
                    url=item_data["url"],
                    canonical_url=item_data["canonical_url"],
                    url_hash=item_data["url_hash"],
                    title=item_data["title"],
                    published_at=item_data.get("published_at"),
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

                # Add to cluster_items join table
                ci = ClusterItem(cluster_id=cluster_id, item_id=item.id)
                session.add(ci)

                # Summarize if relevant or maybe
                if cls_result.relevance in ("relevant", "maybe"):
                    stats["relevant"] += 1
                    sum_result = summarize(
                        title=item_data["title"],
                        text=item_data["text"],
                        source="Google Alerts",
                        date=str(item_data.get("published_at", "")),
                    )
                    item.headline = sum_result.headline
                    item.summary_bullets = sum_result.summary_bullets
                    item.why_it_matters = sum_result.why_it_matters
                    item.tags = sum_result.tags
                    item.entities = sum_result.entities
                    item.geography = sum_result.geography
                    item.effective_date = sum_result.effective_date

                    # Update cluster summary from representative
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

        # Update cursor
        if max_internal_date > (last_internal_date or 0):
            source.last_cursor = str(max_internal_date)
            source.last_successful_run = datetime.now(timezone.utc)
            source.consecutive_failures = 0

        session.commit()

        # Export JSON to storage
        _export_media_json(session)

        # Send digest if requested
        if send_email and (stats["relevant"] > 0 or settings.notifications.send_empty_digest):
            _send_media_digest(session, new_cluster_ids)

        # Finalize run
        run.status = "success"
        run.items_fetched = stats["fetched"]
        run.items_new = stats["new"]
        run.items_relevant = stats["relevant"]
        run.errors = stats["errors"]
        run.finished_at = datetime.now(timezone.utc)
        session.commit()

    except Exception as e:
        logger.exception("Media pipeline failed")
        run.status = "failed"
        run.errors = [str(e)]
        run.finished_at = datetime.now(timezone.utc)
        session.commit()

        # Track source failure
        if source:
            source.consecutive_failures = (source.consecutive_failures or 0) + 1
            session.commit()
        raise
    finally:
        session.close()

    logger.info("Media pipeline complete: %s", stats)
    return stats


def _load_existing_items(session, cluster_type: str) -> list[dict]:
    """Load recent items for dedupe comparison."""
    items = (
        session.query(Item)
        .join(Cluster)
        .filter(Cluster.cluster_type == cluster_type)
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
    """Get recent human feedback labels for few-shot classification."""
    labels = (
        session.query(FeedbackLabel, Item)
        .join(Item, FeedbackLabel.item_id == Item.id)
        .order_by(desc(FeedbackLabel.submitted_at))
        .limit(10)
        .all()
    )
    return [
        {"title": item.title or "", "label": fb.label}
        for fb, item in labels
    ]


def _export_media_json(session) -> None:
    """Build and upload media.json to storage."""
    clusters = session.query(Cluster).filter_by(cluster_type="media").all()
    items = session.query(Item).join(Cluster).filter(Cluster.cluster_type == "media").all()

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
            "id": i.id, "url": i.url, "title": i.title, "source": "Google Alerts",
            "doc_type": i.doc_type or "", "published_at": i.published_at,
            "fetched_at": i.fetched_at, "cluster_id": i.cluster_id, "is_new": i.is_new,
        }
        for i in items
    ]

    json_str = build_media_json(clusters_data, items_data)
    upload_to_storage("media.json", json_str)


def _send_media_digest(session, new_cluster_ids: list[int]) -> None:
    """Send digest for new media clusters."""
    if not new_cluster_ids:
        return

    clusters = session.query(Cluster).filter(Cluster.id.in_(new_cluster_ids)).all()
    relevant = []
    maybe = []

    for c in clusters:
        items = session.query(Item).filter_by(cluster_id=c.id).all()
        sources_list = list({it.source.name if it.source else "Google Alerts" for it in items})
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
        sent = send_digest("media", relevant, maybe)
        if sent:
            digest = Digest(
                digest_type="media",
                recipients=settings.notifications.media_recipients,
                cluster_ids=new_cluster_ids,
                item_count=len(relevant) + len(maybe),
            )
            session.add(digest)
            session.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    run_media_pipeline()
