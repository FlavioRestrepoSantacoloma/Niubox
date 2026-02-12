"""Tests for LLM output JSON schema validation."""
import json

import pytest
from pydantic import ValidationError

from src.core.llm_openai import ClassificationResult, SummaryResult


class TestClassificationResultSchema:
    def test_valid_relevant(self):
        data = {
            "relevance": "relevant",
            "confidence": 0.95,
            "reasons": ["Impacts data privacy regulation"],
            "matched_topics": ["Protección de datos y privacidad"],
            "matched_entities": ["SIC"],
        }
        result = ClassificationResult(**data)
        assert result.relevance == "relevant"
        assert result.confidence == 0.95

    def test_valid_maybe(self):
        data = {
            "relevance": "maybe",
            "confidence": 0.5,
            "reasons": [],
            "matched_topics": [],
            "matched_entities": [],
        }
        result = ClassificationResult(**data)
        assert result.relevance == "maybe"

    def test_valid_not_relevant(self):
        data = {
            "relevance": "not_relevant",
            "confidence": 0.1,
            "reasons": ["Not related to tech regulation"],
            "matched_topics": [],
            "matched_entities": [],
        }
        result = ClassificationResult(**data)
        assert result.relevance == "not_relevant"

    def test_invalid_relevance_value(self):
        data = {
            "relevance": "somewhat_relevant",
            "confidence": 0.5,
            "reasons": [],
            "matched_topics": [],
            "matched_entities": [],
        }
        with pytest.raises(ValidationError):
            ClassificationResult(**data)

    def test_confidence_out_of_range(self):
        data = {
            "relevance": "relevant",
            "confidence": 1.5,
            "reasons": [],
            "matched_topics": [],
            "matched_entities": [],
        }
        with pytest.raises(ValidationError):
            ClassificationResult(**data)

    def test_negative_confidence(self):
        data = {
            "relevance": "relevant",
            "confidence": -0.1,
            "reasons": [],
            "matched_topics": [],
            "matched_entities": [],
        }
        with pytest.raises(ValidationError):
            ClassificationResult(**data)

    def test_missing_required_fields(self):
        with pytest.raises(ValidationError):
            ClassificationResult(relevance="relevant")


class TestSummaryResultSchema:
    def test_valid_summary(self):
        data = {
            "headline": "Nueva resolución sobre datos personales",
            "summary_bullets": ["Punto 1", "Punto 2"],
            "why_it_matters": "Impacta directamente a empresas de tecnología",
            "tags": ["Protección de datos y privacidad"],
            "entities": ["SIC"],
            "geography": ["Colombia"],
            "effective_date": "2026-04-01",
        }
        result = SummaryResult(**data)
        assert result.headline == "Nueva resolución sobre datos personales"
        assert len(result.summary_bullets) == 2

    def test_null_effective_date(self):
        data = {
            "headline": "Test",
            "summary_bullets": ["Bullet"],
            "why_it_matters": "Test",
            "tags": [],
            "entities": [],
            "geography": [],
            "effective_date": None,
        }
        result = SummaryResult(**data)
        assert result.effective_date is None

    def test_empty_bullets_fails(self):
        data = {
            "headline": "Test",
            "summary_bullets": [],
            "why_it_matters": "Test",
            "tags": [],
            "entities": [],
            "geography": [],
            "effective_date": None,
        }
        with pytest.raises(ValidationError):
            SummaryResult(**data)

    def test_from_json_string(self):
        json_str = json.dumps({
            "headline": "Test headline",
            "summary_bullets": ["Point 1"],
            "why_it_matters": "Important",
            "tags": ["Ciberseguridad"],
            "entities": [],
            "geography": ["Colombia"],
            "effective_date": "2026-06-01",
        })
        data = json.loads(json_str)
        result = SummaryResult(**data)
        assert result.headline == "Test headline"


class TestExtractFreshness:
    def test_passes_freshness(self):
        from src.core.extract import passes_freshness_check
        from datetime import datetime

        assert passes_freshness_check(datetime(2026, 3, 15), "https://example.com", "2026-01-01")

    def test_fails_freshness_old_date(self):
        from src.core.extract import passes_freshness_check
        from datetime import datetime

        assert not passes_freshness_check(datetime(2025, 12, 31), "https://example.com", "2026-01-01")

    def test_infer_year_from_url(self):
        from src.core.extract import passes_freshness_check

        assert passes_freshness_check(None, "https://example.com/2026/article", "2026-01-01")

    def test_unknown_date_no_url_hint_fails(self):
        from src.core.extract import passes_freshness_check

        assert not passes_freshness_check(None, "https://example.com/article", "2026-01-01")
