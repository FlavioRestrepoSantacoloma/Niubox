"""Deduplication and clustering logic.

Clustering rules:
  - Same canonical URL → same cluster
  - Embedding cosine similarity >= threshold → same cluster
  - Fuzzy title match + overlapping entities + within time window → same cluster (media)

Clusters at the story/document level.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from thefuzz import fuzz

from src.core.config import settings
from src.core.fetch import canonicalize_url, url_hash
from src.core.llm_openai import cosine_similarity, get_embedding

logger = logging.getLogger(__name__)


def find_matching_cluster(
    new_item: dict,
    existing_items: list[dict],
    cluster_type: str = "media",
) -> int | None:
    """Find an existing cluster that the new item should join.

    Args:
        new_item: Dict with keys: canonical_url, url_hash, title, embedding, published_at, entities
        existing_items: List of dicts with same keys plus cluster_id

    Returns:
        cluster_id if a match is found, else None
    """
    threshold = settings.dedupe.embedding_similarity_threshold
    fuzzy_threshold = settings.dedupe.fuzzy_title_threshold
    time_window = timedelta(hours=settings.dedupe.time_window_hours)

    new_url_hash = new_item.get("url_hash") or url_hash(new_item.get("canonical_url", ""))
    new_title = new_item.get("title", "")
    new_embedding = new_item.get("embedding")
    new_published = new_item.get("published_at")
    new_entities = set(new_item.get("entities", []))

    for existing in existing_items:
        ex_cluster_id = existing.get("cluster_id")
        if ex_cluster_id is None:
            continue

        # Rule 1: Same canonical URL
        ex_url_hash = existing.get("url_hash", "")
        if new_url_hash and ex_url_hash and new_url_hash == ex_url_hash:
            logger.debug("URL hash match → cluster %s", ex_cluster_id)
            return ex_cluster_id

        # Rule 2: Embedding similarity
        if new_embedding and existing.get("embedding"):
            sim = cosine_similarity(new_embedding, existing["embedding"])
            if sim >= threshold:
                logger.debug("Embedding similarity %.3f → cluster %s", sim, ex_cluster_id)
                return ex_cluster_id

        # Rule 3: Fuzzy title + entities + time window (media only)
        if cluster_type == "media":
            if _fuzzy_match(
                new_title,
                existing.get("title", ""),
                new_entities,
                set(existing.get("entities", [])),
                new_published,
                existing.get("published_at"),
                fuzzy_threshold,
                time_window,
            ):
                logger.debug("Fuzzy match → cluster %s", ex_cluster_id)
                return ex_cluster_id

    return None


def _fuzzy_match(
    title_a: str,
    title_b: str,
    entities_a: set,
    entities_b: set,
    date_a: datetime | None,
    date_b: datetime | None,
    fuzzy_threshold: int,
    time_window: timedelta,
) -> bool:
    """Check if two items match via fuzzy title + entities + time window."""
    if not title_a or not title_b:
        return False

    # Title similarity
    ratio = fuzz.token_sort_ratio(title_a, title_b)
    if ratio < fuzzy_threshold:
        return False

    # Overlapping entities
    if entities_a and entities_b:
        overlap = entities_a & entities_b
        if not overlap:
            return False
    # If no entities to compare, rely on title + time

    # Time window
    if date_a and date_b:
        diff = abs((date_a - date_b).total_seconds())
        if diff > time_window.total_seconds():
            return False

    return True


def deduplicate_items(
    new_items: list[dict],
    existing_items: list[dict],
    cluster_type: str = "media",
) -> list[dict]:
    """Assign cluster IDs to new items, merging with existing clusters where appropriate.

    Modifies new_items in place, adding 'cluster_id' and 'is_duplicate' keys.
    Returns only non-duplicate items (new cluster representatives or items added to existing clusters).
    """
    # Build lookup of existing URL hashes
    existing_url_hashes = {it.get("url_hash") for it in existing_items if it.get("url_hash")}

    results = []
    for item in new_items:
        # Check exact duplicate by URL hash
        item_url_hash = item.get("url_hash") or url_hash(item.get("canonical_url", ""))
        item["url_hash"] = item_url_hash

        if item_url_hash in existing_url_hashes:
            item["is_duplicate"] = True
            item["cluster_id"] = None
            logger.debug("Exact URL duplicate skipped: %s", item.get("url", ""))
            continue

        # Try to find matching cluster
        cluster_id = find_matching_cluster(item, existing_items + results, cluster_type)
        item["cluster_id"] = cluster_id
        item["is_duplicate"] = False

        # Add to lookup for subsequent items
        existing_url_hashes.add(item_url_hash)
        results.append(item)

    return results
