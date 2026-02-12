"""Tests for deduplication and clustering logic."""
from datetime import datetime, timedelta

import pytest

from src.core.dedupe import _fuzzy_match, deduplicate_items, find_matching_cluster


class TestFuzzyMatch:
    def test_similar_titles_match(self):
        assert _fuzzy_match(
            "Colombia aprueba nueva ley de datos personales",
            "Colombia aprueba ley de datos personales nueva",
            {"Colombia", "datos personales"},
            {"Colombia", "datos personales"},
            datetime(2026, 3, 1),
            datetime(2026, 3, 2),
            fuzzy_threshold=85,
            time_window=timedelta(hours=48),
        )

    def test_different_titles_no_match(self):
        assert not _fuzzy_match(
            "Nueva ley de transporte en Colombia",
            "Reforma tributaria aprobada por el Congreso",
            {"Colombia"},
            {"Congreso"},
            datetime(2026, 3, 1),
            datetime(2026, 3, 2),
            fuzzy_threshold=85,
            time_window=timedelta(hours=48),
        )

    def test_same_title_outside_time_window(self):
        assert not _fuzzy_match(
            "Decreto 123 de 2026",
            "Decreto 123 de 2026",
            set(),
            set(),
            datetime(2026, 1, 1),
            datetime(2026, 3, 1),
            fuzzy_threshold=85,
            time_window=timedelta(hours=48),
        )

    def test_empty_titles(self):
        assert not _fuzzy_match("", "", set(), set(), None, None, 85, timedelta(hours=48))


class TestDeduplicateItems:
    def test_exact_url_duplicate(self):
        existing = [
            {
                "url_hash": "abc123",
                "canonical_url": "https://example.com/art1",
                "title": "Article 1",
                "embedding": None,
                "published_at": None,
                "entities": [],
                "cluster_id": 1,
            }
        ]
        new_items = [
            {
                "url": "https://example.com/art1",
                "canonical_url": "https://example.com/art1",
                "url_hash": "abc123",
                "title": "Article 1",
                "embedding": None,
                "published_at": None,
                "entities": [],
            }
        ]
        result = deduplicate_items(new_items, existing)
        assert len(result) == 0  # exact duplicate skipped

    def test_new_item_no_match(self):
        existing = [
            {
                "url_hash": "abc123",
                "canonical_url": "https://example.com/art1",
                "title": "Article 1",
                "embedding": None,
                "published_at": None,
                "entities": [],
                "cluster_id": 1,
            }
        ]
        new_items = [
            {
                "url": "https://example.com/art2",
                "canonical_url": "https://example.com/art2",
                "url_hash": "def456",
                "title": "Completely Different Article",
                "embedding": None,
                "published_at": None,
                "entities": [],
            }
        ]
        result = deduplicate_items(new_items, existing)
        assert len(result) == 1
        assert result[0]["cluster_id"] is None  # new cluster needed
