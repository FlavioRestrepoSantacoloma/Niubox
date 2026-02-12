"""Export JSON payloads and upload to Supabase Storage."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from src.core.config import settings

logger = logging.getLogger(__name__)


def build_media_json(clusters: list[dict], items: list[dict]) -> str:
    """Build media.json payload for the dashboard."""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pipeline": "media",
        "clusters": _serialize_clusters(clusters, items),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def build_regulatory_json(clusters: list[dict], items: list[dict]) -> str:
    """Build regulatory.json payload for the dashboard."""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pipeline": "regulatory",
        "clusters": _serialize_clusters(clusters, items),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def build_metrics_json(runs: list[dict]) -> str:
    """Build metrics.json for monitoring."""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runs": runs,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _serialize_clusters(clusters: list[dict], items: list[dict]) -> list[dict]:
    """Convert cluster + items data into the dashboard-ready format."""
    items_by_cluster: dict[int, list[dict]] = {}
    for item in items:
        cid = item.get("cluster_id")
        if cid is not None:
            items_by_cluster.setdefault(cid, []).append(item)

    result = []
    for cluster in clusters:
        cid = cluster.get("id")
        cluster_items = items_by_cluster.get(cid, [])
        # Pick representative item
        rep = cluster_items[0] if cluster_items else {}

        sources_list = list({it.get("source", "") for it in cluster_items if it.get("source")})

        entry = {
            "id": cid,
            "cluster_id": cid,
            "headline": cluster.get("headline") or rep.get("title", ""),
            "title": rep.get("title", ""),
            "url": rep.get("url", ""),
            "sources": sources_list,
            "sources_display": ", ".join(sources_list),
            "doc_type": rep.get("doc_type", ""),
            "published_at": _isoformat(rep.get("published_at")),
            "fetched_at": _isoformat(rep.get("fetched_at")),
            "date_display": _format_date(rep.get("published_at")),
            "relevance": cluster.get("relevance", ""),
            "confidence": cluster.get("confidence", 0),
            "tags": cluster.get("tags", []),
            "entities": cluster.get("entities", []),
            "summary_bullets": cluster.get("summary_bullets", []),
            "why_it_matters": cluster.get("why_it_matters", ""),
            "is_new": cluster.get("is_new", False),
            "item_count": len(cluster_items),
        }
        result.append(entry)

    return result


def _isoformat(dt) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    return dt.isoformat()


def _format_date(dt) -> str:
    if dt is None:
        return ""
    if isinstance(dt, str):
        return dt[:10]
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%d")
    return str(dt)


def upload_to_storage(filename: str, content: str) -> bool:
    """Upload a JSON file to Supabase Storage bucket.

    Uses Supabase REST API directly for storage operations.
    """
    import requests as http_requests

    bucket = settings.supabase.storage_bucket
    base_url = settings.supabase.url
    key = settings.supabase.service_role_key

    if not base_url or not key:
        logger.error("Supabase credentials not configured; cannot upload %s", filename)
        return False

    storage_url = f"{base_url}/storage/v1/object/{bucket}/{filename}"
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        "Content-Type": "application/json",
        "Cache-Control": "public, max-age=300",
        "x-upsert": "true",
    }

    try:
        resp = http_requests.post(storage_url, headers=headers, data=content.encode("utf-8"), timeout=30)
        if resp.status_code in (200, 201):
            logger.info("Uploaded %s to Supabase Storage (%s)", filename, bucket)
            return True
        else:
            logger.error("Upload failed for %s: %s %s", filename, resp.status_code, resp.text[:500])
            return False
    except Exception:
        logger.exception("Failed to upload %s to storage", filename)
        return False


def get_public_url(filename: str) -> str:
    """Get the public URL for an object in the Supabase Storage bucket."""
    base_url = settings.supabase.url
    bucket = settings.supabase.storage_bucket
    return f"{base_url}/storage/v1/object/public/{bucket}/{filename}"
