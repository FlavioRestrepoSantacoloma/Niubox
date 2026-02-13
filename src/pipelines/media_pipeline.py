"""Media Monitoring Pipeline: Google Alerts → Gmail → dedupe → batch classify → batch summarize → digest.

API call efficiency:
1. Fetch phase: NO LLM calls – compare against DB hashes first.
2. Embeddings: only for genuinely new items, batched.
3. Classification: ONE batch call per run (gpt-4o-mini).
4. Summarization: ONE batch call for relevant/maybe items (gpt-4o).
5. If ZERO new items: skip ALL LLM processing entirely.
"""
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
from src.core.llm_openai import (
    CostTracker,
    batch_classify,
    batch_summarize,
    get_embeddings,
)
from src.core.notifiers import send_admin_alert, send_digest

logger = logging.getLogger(__name__)


def run_media_pipeline(send_email: bool = True) -> dict:
    """Execute the full media monitoring pipeline with batch LLM processing."""
    session = get_session()
    run = Run(pipeline="media", status="running")
    session.add(run)
    session.commit()

    tracker = CostTracker()
    stats = {
        "fetched": 0, "already_processed": 0, "new": 0, "relevant": 0,
        "llm_skipped": False, "errors": [],
    }

    try:
        # ── Check circuit breaker before starting ────────────
        if tracker.check_circuit_breaker(session):
            logger.warning("Run #%d: Circuit breaker active – skipping entire run", run.id)
            run.status = "skipped"
            run.llm_skipped = True
            run.finished_at = datetime.now(timezone.utc)
            session.commit()
            send_admin_alert("Circuit breaker triggered", "Daily OpenAI cost limit reached. Media pipeline skipped.")
            return stats

        # ── Ensure source exists ─────────────────────────────
        source = session.query(Source).filter_by(name="google_alerts_gmail").first()
        if not source:
            source = Source(
                name="google_alerts_gmail", source_type="media",
                url="gmail:niuboxalerts@gmail.com", adapter_name="gmail",
            )
            session.add(source)
            session.commit()

        last_internal_date = int(source.last_cursor) if source.last_cursor else None

        # ── PHASE 1: Fetch (NO LLM calls) ───────────────────
        from src.core.gmail_client import fetch_alert_messages

        messages = fetch_alert_messages(since_internal_date=last_internal_date)
        logger.info("Fetched %d alert messages", len(messages))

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

        # ── PHASE 2: Hash-based dedup against DB (NO LLM) ───
        new_items_data: list[dict] = []
        already_processed = 0

        for url_info in all_urls:
            try:
                raw_url = url_info["url"]
                canonical = canonicalize_url(raw_url)
                uhash = url_hash(canonical)

                # Check DB by hash – no LLM call needed
                existing = session.query(Item).filter_by(url_hash=uhash).first()
                if existing:
                    already_processed += 1
                    continue

                # Fetch and extract article text
                resp = fetch_url(raw_url)
                extracted = extract_html(resp.text, url=raw_url)

                if not passes_freshness_check(
                    extracted.get("published_at"), raw_url, settings.freshness.min_date
                ):
                    logger.debug("Skipped (freshness): %s", raw_url)
                    continue

                new_items_data.append({
                    "url": raw_url,
                    "canonical_url": canonical,
                    "url_hash": uhash,
                    "title": extracted["title"],
                    "text": extracted["text"],
                    "snippet": extracted["snippet"],
                    "published_at": extracted.get("published_at"),
                    "source_id": source.id,
                    "source_name": "Google Alerts",
                    "entities": [],
                })
            except Exception as e:
                logger.warning("Error processing URL %s: %s", url_info.get("url", "?"), e)
                stats["errors"].append(str(e)[:200])

        stats["already_processed"] = already_processed

        # ── If ZERO new items → skip ALL LLM processing ─────
        if not new_items_data:
            logger.info(
                "Run #%d: Found %d items, %d already processed, 0 new – skipped LLM processing: yes",
                run.id, stats["fetched"], already_processed,
            )
            stats["llm_skipped"] = True
            _finalize_run(run, stats, tracker, session, source, max_internal_date, last_internal_date)
            if send_email:
                _export_media_json(session)
            return stats

        # ── PHASE 3: Batch embeddings for new items only ─────
        embed_texts = [f"{it['title']} {it['snippet']}" for it in new_items_data]
        embeddings = get_embeddings(embed_texts, tracker=tracker)
        for i, emb in enumerate(embeddings):
            new_items_data[i]["embedding"] = emb

        # ── Deduplicate/cluster ──────────────────────────────
        existing_items = _load_existing_items(session, "media")
        deduped = deduplicate_items(new_items_data, existing_items, cluster_type="media")
        stats["new"] = len(deduped)

        if not deduped:
            logger.info(
                "Run #%d: Found %d items, %d already processed, 0 after dedupe – skipped LLM processing: yes",
                run.id, stats["fetched"], already_processed,
            )
            stats["llm_skipped"] = True
            _finalize_run(run, stats, tracker, session, source, max_internal_date, last_internal_date)
            if send_email:
                _export_media_json(session)
            return stats

        logger.info(
            "Run #%d: Found %d items, %d already processed, %d new – skipped LLM processing: no",
            run.id, stats["fetched"], already_processed, len(deduped),
        )

        # ── PHASE 4: Batch classification (ONE call) ─────────
        # Assign stable IDs for batch mapping
        for i, item in enumerate(deduped):
            item["id"] = item["url_hash"]

        feedback = _get_recent_feedback(session)
        classifications = batch_classify(deduped, feedback_labels=feedback, tracker=tracker)

        # ── PHASE 5: Store items + clusters, collect relevant/maybe for summarization ──
        new_cluster_ids: list[int] = []
        items_to_summarize: list[dict] = []
        stored_items: dict[str, Item] = {}  # url_hash → Item ORM object

        for item_data in deduped:
            item_id = item_data["url_hash"]
            cls_result = classifications.get(item_id)
            if not cls_result:
                continue

            # Create or join cluster
            cluster_id = item_data.get("cluster_id")
            if cluster_id is None:
                cluster = Cluster(
                    cluster_type="media", relevance=cls_result.relevance,
                    confidence=cls_result.confidence, is_new=True,
                )
                session.add(cluster)
                session.flush()
                cluster_id = cluster.id
                new_cluster_ids.append(cluster_id)

            item = Item(
                source_id=source.id, url=item_data["url"],
                canonical_url=item_data["canonical_url"], url_hash=item_data["url_hash"],
                title=item_data["title"], published_at=item_data.get("published_at"),
                raw_text=item_data["text"], text_snippet=item_data["snippet"],
                embedding=item_data.get("embedding"),
                relevance=cls_result.relevance, confidence=cls_result.confidence,
                reasons=cls_result.reasons, matched_topics=cls_result.matched_topics,
                matched_entities=cls_result.matched_entities,
                cluster_id=cluster_id, is_new=True,
            )
            session.add(item)
            session.flush()
            session.add(ClusterItem(cluster_id=cluster_id, item_id=item.id))
            stored_items[item_id] = item

            if cls_result.relevance in ("relevant", "maybe"):
                stats["relevant"] += 1
                items_to_summarize.append({
                    "id": item_id,
                    "title": item_data["title"],
                    "text": item_data["text"],
                    "source_name": "Google Alerts",
                    "doc_type": "",
                    "published_at": item_data.get("published_at"),
                    "issuing_entity": "",
                    "cluster_id": cluster_id,
                })

        # ── PHASE 6: Batch summarization for relevant/maybe ──
        if items_to_summarize:
            summaries = batch_summarize(items_to_summarize, tracker=tracker)

            for item_data in items_to_summarize:
                item_id = item_data["id"]
                sum_result = summaries.get(item_id)
                if not sum_result:
                    continue

                item_obj = stored_items.get(item_id)
                if item_obj:
                    item_obj.headline = sum_result.headline
                    item_obj.summary_bullets = sum_result.summary_bullets
                    item_obj.why_it_matters = sum_result.why_it_matters
                    item_obj.tags = sum_result.tags
                    item_obj.entities = sum_result.entities
                    item_obj.geography = sum_result.geography
                    item_obj.effective_date = sum_result.effective_date

                # Update cluster
                cluster_obj = session.query(Cluster).get(item_data["cluster_id"])
                if cluster_obj and not cluster_obj.headline:
                    cluster_obj.headline = sum_result.headline
                    cluster_obj.summary_bullets = sum_result.summary_bullets
                    cluster_obj.why_it_matters = sum_result.why_it_matters
                    cluster_obj.tags = sum_result.tags
                    cluster_obj.entities = sum_result.entities
                    if item_obj:
                        cluster_obj.representative_item_id = item_obj.id

        # ── Finalize ─────────────────────────────────────────
        _finalize_run(run, stats, tracker, session, source, max_internal_date, last_internal_date)

        _export_media_json(session)

        if send_email and (stats["relevant"] > 0 or settings.notifications.send_empty_digest):
            _send_media_digest(session, new_cluster_ids)

    except Exception as e:
        logger.exception("Media pipeline failed")
        run.status = "failed"
        run.errors = [str(e)]
        run.api_calls = tracker.api_calls
        run.estimated_cost_usd = tracker.estimated_cost_usd
        run.finished_at = datetime.now(timezone.utc)
        session.commit()

        if source:
            source.consecutive_failures = (source.consecutive_failures or 0) + 1
            session.commit()
        raise
    finally:
        session.close()

    logger.info("Media pipeline complete: %s", stats)
    return stats


def _finalize_run(run, stats, tracker, session, source, max_internal_date, last_internal_date):
    """Finalize run record and update source cursor."""
    if max_internal_date > (last_internal_date or 0):
        source.last_cursor = str(max_internal_date)
        source.last_successful_run = datetime.now(timezone.utc)
        source.consecutive_failures = 0

    run.status = "success"
    run.items_fetched = stats["fetched"]
    run.items_already_processed = stats["already_processed"]
    run.items_new = stats["new"]
    run.items_relevant = stats["relevant"]
    run.llm_skipped = stats["llm_skipped"]
    run.api_calls = tracker.api_calls
    run.estimated_cost_usd = tracker.estimated_cost_usd
    run.errors = stats["errors"]
    run.finished_at = datetime.now(timezone.utc)
    session.commit()

    logger.info(
        "Run #%d stats: fetched=%d, already_processed=%d, new=%d, relevant=%d, "
        "llm_skipped=%s, api_calls=%d, est_cost=$%.4f",
        run.id, stats["fetched"], stats["already_processed"], stats["new"],
        stats["relevant"], stats["llm_skipped"], tracker.api_calls, tracker.estimated_cost_usd,
    )


def _load_existing_items(session, cluster_type: str) -> list[dict]:
    items = (
        session.query(Item).join(Cluster).filter(Cluster.cluster_type == cluster_type)
        .order_by(desc(Item.created_at)).limit(500).all()
    )
    return [
        {
            "url_hash": it.url_hash, "canonical_url": it.canonical_url,
            "title": it.title, "embedding": it.embedding,
            "published_at": it.published_at, "entities": it.entities or [],
            "cluster_id": it.cluster_id,
        }
        for it in items
    ]


def _get_recent_feedback(session) -> list[dict]:
    labels = (
        session.query(FeedbackLabel, Item)
        .join(Item, FeedbackLabel.item_id == Item.id)
        .order_by(desc(FeedbackLabel.submitted_at)).limit(10).all()
    )
    return [{"title": item.title or "", "label": fb.label} for fb, item in labels]


def _export_media_json(session) -> None:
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
    if not new_cluster_ids:
        return

    clusters = session.query(Cluster).filter(Cluster.id.in_(new_cluster_ids)).all()
    relevant, maybe = [], []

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
                digest_type="media", recipients=settings.notifications.media_recipients,
                cluster_ids=new_cluster_ids, item_count=len(relevant) + len(maybe),
            )
            session.add(digest)
            session.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    run_media_pipeline()
