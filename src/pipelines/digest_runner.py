"""Digest runner – sends email digests for new items since last digest."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import desc

from src.core.config import settings
from src.core.db import Cluster, Digest, Item, get_session
from src.core.notifiers import send_digest

logger = logging.getLogger(__name__)


def run_digest(digest_type: str = "media") -> dict:
    """Send digest for new clusters since the last digest of this type.

    Args:
        digest_type: "media" or "regulatory"
    """
    session = get_session()
    stats = {"sent": False, "relevant": 0, "maybe": 0}

    try:
        # Find last digest of this type
        last_digest = (
            session.query(Digest)
            .filter_by(digest_type=digest_type)
            .order_by(desc(Digest.sent_at))
            .first()
        )
        since = last_digest.sent_at if last_digest else datetime(2026, 1, 1, tzinfo=timezone.utc)

        # Find new clusters
        new_clusters = (
            session.query(Cluster)
            .filter(
                Cluster.cluster_type == digest_type,
                Cluster.first_seen > since,
                Cluster.relevance.in_(["relevant", "maybe"]),
            )
            .all()
        )

        if not new_clusters and not settings.notifications.send_empty_digest:
            logger.info("No new %s clusters since %s; skipping digest", digest_type, since)
            return stats

        relevant_entries = []
        maybe_entries = []

        for c in new_clusters:
            items = session.query(Item).filter_by(cluster_id=c.id).all()
            rep = items[0] if items else None
            sources_list = list({it.issuing_entity or (it.source.name if it.source else "") for it in items})

            entry = {
                "headline": c.headline or (rep.title if rep else ""),
                "title": rep.title if rep else "",
                "url": rep.url if rep else "",
                "sources_display": ", ".join(s for s in sources_list if s),
                "doc_type": rep.doc_type if rep else "",
                "date_display": str(rep.published_at)[:10] if rep and rep.published_at else "",
                "tags": c.tags or [],
                "summary_bullets": c.summary_bullets or [],
                "why_it_matters": c.why_it_matters or "",
            }
            if c.relevance == "relevant":
                relevant_entries.append(entry)
            else:
                maybe_entries.append(entry)

        stats["relevant"] = len(relevant_entries)
        stats["maybe"] = len(maybe_entries)

        sent = send_digest(digest_type, relevant_entries, maybe_entries)
        stats["sent"] = sent

        if sent:
            digest = Digest(
                digest_type=digest_type,
                recipients=(
                    settings.notifications.media_recipients
                    if digest_type == "media"
                    else settings.notifications.regulatory_recipients
                ),
                cluster_ids=[c.id for c in new_clusters],
                item_count=len(relevant_entries) + len(maybe_entries),
            )
            session.add(digest)
            session.commit()

            # Mark clusters as no longer new
            for c in new_clusters:
                c.is_new = False
            session.commit()

    except Exception as e:
        logger.exception("Digest runner failed for %s", digest_type)
        raise
    finally:
        session.close()

    return stats


def run_daily_recap() -> dict:
    """Send a combined daily recap digest."""
    session = get_session()
    stats = {"sent": False}

    try:
        import pytz
        tz = pytz.timezone(settings.scheduling.timezone)
        now = datetime.now(tz)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_start_utc = today_start.astimezone(timezone.utc)

        # Find all clusters from today
        today_clusters = (
            session.query(Cluster)
            .filter(
                Cluster.first_seen >= today_start_utc,
                Cluster.relevance.in_(["relevant", "maybe"]),
            )
            .all()
        )

        if not today_clusters and not settings.notifications.send_empty_digest:
            logger.info("No clusters today for daily recap")
            return stats

        relevant_entries = []
        maybe_entries = []

        for c in today_clusters:
            items = session.query(Item).filter_by(cluster_id=c.id).all()
            rep = items[0] if items else None
            sources_list = list({it.issuing_entity or (it.source.name if it.source else "") for it in items})

            entry = {
                "headline": c.headline or (rep.title if rep else ""),
                "title": rep.title if rep else "",
                "url": rep.url if rep else "",
                "sources_display": ", ".join(s for s in sources_list if s),
                "doc_type": rep.doc_type if rep else "",
                "date_display": str(rep.published_at)[:10] if rep and rep.published_at else "",
                "tags": c.tags or [],
                "summary_bullets": c.summary_bullets or [],
                "why_it_matters": c.why_it_matters or "",
            }
            if c.relevance == "relevant":
                relevant_entries.append(entry)
            else:
                maybe_entries.append(entry)

        # Send to both media and regulatory recipients
        all_recipients = list(set(
            settings.notifications.media_recipients + settings.notifications.regulatory_recipients
        ))
        sent = send_digest("daily_recap", relevant_entries, maybe_entries, recipients=all_recipients)
        stats["sent"] = sent

        if sent:
            digest = Digest(
                digest_type="daily_recap",
                recipients=all_recipients,
                cluster_ids=[c.id for c in today_clusters],
                item_count=len(relevant_entries) + len(maybe_entries),
            )
            session.add(digest)
            session.commit()

    except Exception:
        logger.exception("Daily recap failed")
        raise
    finally:
        session.close()

    return stats


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    cmd = sys.argv[1] if len(sys.argv) > 1 else "media"
    if cmd == "daily_recap":
        run_daily_recap()
    else:
        run_digest(cmd)
