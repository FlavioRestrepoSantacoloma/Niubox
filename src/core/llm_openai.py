"""OpenAI provider – batch classification, summarization, embeddings, and cost tracking.

Key efficiency rules:
- Classification uses gpt-4o-mini (cheap) with batch array I/O.
- Summarization uses gpt-4o (quality) with batch support.
- Embeddings are always batched via the API.
- A per-run cost tracker prevents exceeding daily limits.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.config import RELEVANCE_TAGS, settings

logger = logging.getLogger(__name__)

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=settings.openai.api_key)
    return _client


# ── Cost tracking ────────────────────────────────────────────

# Approximate cost per 1K tokens (input, output) for each model
_COST_PER_1K: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.00015, 0.0006),
    "gpt-4o": (0.0025, 0.01),
    "text-embedding-3-small": (0.00002, 0.0),
}


@dataclass
class CostTracker:
    """Tracks API call count and estimated cost within a pipeline run."""
    api_calls: int = 0
    estimated_cost_usd: float = 0.0
    _daily_total: float | None = None

    def record(self, model: str, input_tokens: int, output_tokens: int) -> None:
        self.api_calls += 1
        rates = _COST_PER_1K.get(model, (0.003, 0.006))
        cost = (input_tokens / 1000) * rates[0] + (output_tokens / 1000) * rates[1]
        self.estimated_cost_usd += cost

    def check_circuit_breaker(self, session=None) -> bool:
        """Return True if daily cost limit is exceeded."""
        limit = settings.openai.daily_cost_limit_usd
        if limit <= 0:
            return False

        # Check today's accumulated cost from DB if we have a session
        if session is not None and self._daily_total is None:
            self._daily_total = _get_todays_cost(session)

        daily = (self._daily_total or 0.0) + self.estimated_cost_usd
        if daily >= limit:
            logger.warning(
                "CIRCUIT BREAKER: daily cost $%.4f exceeds limit $%.2f – pausing LLM processing",
                daily, limit,
            )
            return True
        return False


def _get_todays_cost(session) -> float:
    """Sum estimated_cost_usd from all runs today."""
    from src.core.db import Run

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    result = (
        session.query(Run)
        .filter(Run.started_at >= today_start, Run.estimated_cost_usd.isnot(None))
        .all()
    )
    return sum(r.estimated_cost_usd or 0 for r in result)


# ── Pydantic schemas for strict validation ──────────────────


class ClassificationResult(BaseModel):
    relevance: str = Field(pattern=r"^(relevant|maybe|not_relevant)$")
    confidence: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)
    matched_topics: list[str] = Field(default_factory=list)
    matched_entities: list[str] = Field(default_factory=list)


class BatchClassificationItem(BaseModel):
    id: str
    relevance: str = Field(pattern=r"^(relevant|maybe|not_relevant)$")
    confidence: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)
    matched_topics: list[str] = Field(default_factory=list)
    matched_entities: list[str] = Field(default_factory=list)


class BatchClassificationResult(BaseModel):
    items: list[BatchClassificationItem]


class SummaryResult(BaseModel):
    headline: str
    summary_bullets: list[str] = Field(min_length=1)
    why_it_matters: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    geography: list[str] = Field(default_factory=list)
    effective_date: str | None = None


class BatchSummaryItem(BaseModel):
    id: str
    headline: str
    summary_bullets: list[str] = Field(min_length=1)
    why_it_matters: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    geography: list[str] = Field(default_factory=list)
    effective_date: str | None = None


class BatchSummaryResult(BaseModel):
    items: list[BatchSummaryItem]


# ── Prompt templates ────────────────────────────────────────

BATCH_CLASSIFIER_SYSTEM = """You are a legal/regulatory relevance classifier for NIUBOX, a Colombian law firm
specializing in digital business, tech regulation, data privacy, cybersecurity, telecom,
competition, consumer protection, IP, fintech, mobility/transport, health regulation, and labor regulation.

Classify EACH document's relevance to NIUBOX's practice areas and clients. Prioritize:
- Impacts on compliance/operations of digital/tech businesses and regulated markets
- New obligations, sanctions, licensing, reporting requirements
- Enforcement priorities and precedents
- Public consultations that may affect tech/digital sectors

Available topic tags:
{tags}

You will receive an array of documents. Return ONLY a JSON object (no markdown) with this schema:
{{
  "items": [
    {{
      "id": "<document id>",
      "relevance": "relevant" | "maybe" | "not_relevant",
      "confidence": 0.0-1.0,
      "reasons": ["reason1", ...],
      "matched_topics": ["topic1", ...],
      "matched_entities": ["entity1", ...]
    }},
    ...
  ]
}}

Return one entry per input document, in the same order. Use the exact "id" from each input."""

BATCH_CLASSIFIER_USER = """Documents to classify:

{documents_json}

{feedback_examples}

Classify each document's relevance to NIUBOX's practice areas."""

BATCH_SUMMARIZER_SYSTEM = """You are a legal/regulatory summarizer for NIUBOX. Given an array of documents,
produce a structured summary for EACH in Spanish. Focus on actionable intelligence for
digital/tech businesses and regulated sectors in Colombia.

Return ONLY a JSON object (no markdown) with this schema:
{{
  "items": [
    {{
      "id": "<document id>",
      "headline": "concise headline in Spanish",
      "summary_bullets": ["bullet1", "bullet2", ...],
      "why_it_matters": "why this matters for NIUBOX clients",
      "tags": ["tag1", "tag2", ...],
      "entities": ["entity1", ...],
      "geography": ["Colombia", ...],
      "effective_date": "YYYY-MM-DD or null"
    }},
    ...
  ]
}}

Return one entry per input document, in the same order. Use the exact "id" from each input."""

BATCH_SUMMARIZER_USER = """Documents to summarize:

{documents_json}

Summarize each document for NIUBOX's clients."""

# Single-item fallback prompts
CLASSIFIER_SYSTEM = """You are a legal/regulatory relevance classifier for NIUBOX, a Colombian law firm
specializing in digital business, tech regulation, data privacy, cybersecurity, telecom,
competition, consumer protection, IP, fintech, mobility/transport, health regulation, and labor regulation.

Classify the document's relevance. Return ONLY JSON:
{{
  "relevance": "relevant" | "maybe" | "not_relevant",
  "confidence": 0.0-1.0,
  "reasons": ["reason1", ...],
  "matched_topics": ["topic1", ...],
  "matched_entities": ["entity1", ...]
}}

Available topic tags:
{tags}"""

CLASSIFIER_USER = """- Title: {title}
- Source: {source}
- Doc type: {doc_type}
- Date: {date}
- Issuing entity: {issuing_entity}

Text:
{text}

{feedback_examples}

Classify this document's relevance to NIUBOX's practice areas."""

SUMMARIZER_SYSTEM = """You are a legal/regulatory summarizer for NIUBOX. Return ONLY JSON:
{{
  "headline": "concise headline in Spanish",
  "summary_bullets": ["bullet1", "bullet2", ...],
  "why_it_matters": "why this matters for NIUBOX clients",
  "tags": ["tag1", "tag2", ...],
  "entities": ["entity1", ...],
  "geography": ["Colombia", ...],
  "effective_date": "YYYY-MM-DD or null"
}}"""

SUMMARIZER_USER = """- Title: {title}
- Source: {source}
- Doc type: {doc_type}
- Date: {date}
- Issuing entity: {issuing_entity}

Text:
{text}

Summarize this document for NIUBOX's clients."""

REPAIR_PROMPT = """The following JSON was invalid. Fix it to match the required schema exactly.
Only return the corrected JSON, nothing else.

Invalid JSON:
{bad_json}

Error: {error}

Required schema fields: {schema_fields}"""


# ── Core functions ──────────────────────────────────────────

MAX_SUMMARY_TEXT = 6000


def _chat(
    system: str,
    user: str,
    max_tokens: int = 1500,
    model: str | None = None,
    tracker: CostTracker | None = None,
) -> str:
    """Send a chat completion request and return the response text."""
    client = _get_client()
    use_model = model or settings.openai.classify_model
    resp = client.chat.completions.create(
        model=use_model,
        temperature=settings.openai.temperature,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    result = resp.choices[0].message.content.strip()
    if tracker and resp.usage:
        tracker.record(use_model, resp.usage.prompt_tokens, resp.usage.completion_tokens)
    return result


def _strip_code_fences(text: str) -> str:
    """Strip markdown code fences from LLM output."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)
    return text


def _parse_json_with_retry(
    raw: str,
    schema_cls: type[BaseModel],
    system: str,
    user: str,
    max_retries: int = 2,
    model: str | None = None,
    tracker: CostTracker | None = None,
) -> BaseModel:
    """Parse JSON output from LLM, retry with repair prompt if invalid."""
    for attempt in range(max_retries + 1):
        text = _strip_code_fences(raw)
        try:
            data = json.loads(text)
            return schema_cls(**data)
        except (json.JSONDecodeError, ValidationError) as exc:
            error_msg = str(exc)
            logger.warning("JSON parse attempt %d failed: %s", attempt + 1, error_msg[:300])
            if attempt < max_retries:
                repair_user = REPAIR_PROMPT.format(
                    bad_json=text[:2000],
                    error=error_msg[:500],
                    schema_fields=", ".join(schema_cls.model_fields.keys()),
                )
                raw = _chat("Fix this JSON.", repair_user, model=model, tracker=tracker)
            else:
                raise ValueError(
                    f"Failed to parse LLM output after {max_retries + 1} attempts: {error_msg}"
                ) from exc
    raise RuntimeError("Unreachable")


def _build_feedback_examples(feedback_labels: list[dict] | None) -> str:
    if not feedback_labels:
        return ""
    lines = ["Previous human classifications (use as guidance):"]
    for fb in feedback_labels[:5]:
        lines.append(f'- "{fb.get("title", "")}" → {fb.get("label", "")}')
    return "\n".join(lines)


# ── Batch classification ────────────────────────────────────


def batch_classify(
    items: list[dict],
    feedback_labels: list[dict] | None = None,
    tracker: CostTracker | None = None,
) -> dict[str, ClassificationResult]:
    """Classify multiple documents in batched LLM calls.

    Args:
        items: List of dicts with keys: id, title, text/snippet, source, doc_type, date, issuing_entity
        feedback_labels: Optional few-shot feedback examples
        tracker: Optional cost tracker

    Returns:
        Dict mapping item id (str) → ClassificationResult
    """
    if not items:
        return {}

    results: dict[str, ClassificationResult] = {}
    batch_size = settings.openai.max_batch_size

    for batch_start in range(0, len(items), batch_size):
        batch = items[batch_start : batch_start + batch_size]
        batch_results = _classify_batch(batch, feedback_labels, tracker)
        results.update(batch_results)

    return results


def _classify_batch(
    batch: list[dict],
    feedback_labels: list[dict] | None,
    tracker: CostTracker | None,
) -> dict[str, ClassificationResult]:
    docs_for_prompt = []
    for item in batch:
        docs_for_prompt.append({
            "id": str(item.get("id", item.get("url_hash", ""))),
            "title": item.get("title", "Unknown"),
            "source": item.get("source_name", item.get("source", "Unknown")),
            "doc_type": item.get("doc_type", "Unknown"),
            "date": str(item.get("published_at", item.get("date", "Unknown"))),
            "issuing_entity": item.get("issuing_entity", ""),
            "text": (item.get("snippet") or item.get("text", ""))[:1500],
        })

    system = BATCH_CLASSIFIER_SYSTEM.format(tags="\n".join(f"- {t}" for t in RELEVANCE_TAGS))
    user = BATCH_CLASSIFIER_USER.format(
        documents_json=json.dumps(docs_for_prompt, ensure_ascii=False, indent=1),
        feedback_examples=_build_feedback_examples(feedback_labels),
    )

    max_tokens = min(4096, len(batch) * 250 + 200)
    model = settings.openai.classify_model

    try:
        raw = _chat(system, user, max_tokens=max_tokens, model=model, tracker=tracker)
        parsed = _parse_json_with_retry(
            raw, BatchClassificationResult, system, user, model=model, tracker=tracker,
        )

        results: dict[str, ClassificationResult] = {}
        for item_result in parsed.items:
            results[item_result.id] = ClassificationResult(
                relevance=item_result.relevance,
                confidence=item_result.confidence,
                reasons=item_result.reasons,
                matched_topics=item_result.matched_topics,
                matched_entities=item_result.matched_entities,
            )
        return results
    except Exception as e:
        logger.warning("Batch classification failed, falling back to individual calls: %s", e)
        return _classify_individually(batch, feedback_labels, tracker)


def _classify_individually(
    batch: list[dict],
    feedback_labels: list[dict] | None,
    tracker: CostTracker | None,
) -> dict[str, ClassificationResult]:
    results: dict[str, ClassificationResult] = {}
    model = settings.openai.classify_model

    for item in batch:
        item_id = str(item.get("id", item.get("url_hash", "")))
        try:
            system = CLASSIFIER_SYSTEM.format(tags="\n".join(f"- {t}" for t in RELEVANCE_TAGS))
            user = CLASSIFIER_USER.format(
                title=item.get("title", "Unknown"),
                source=item.get("source_name", item.get("source", "Unknown")),
                doc_type=item.get("doc_type", "Unknown"),
                date=str(item.get("published_at", item.get("date", "Unknown"))),
                issuing_entity=item.get("issuing_entity", "Unknown"),
                text=(item.get("snippet") or item.get("text", ""))[:2000],
                feedback_examples=_build_feedback_examples(feedback_labels),
            )
            raw = _chat(system, user, model=model, tracker=tracker)
            result = _parse_json_with_retry(
                raw, ClassificationResult, system, user, model=model, tracker=tracker,
            )
            results[item_id] = result
        except Exception as e:
            logger.warning("Individual classification failed for %s: %s", item_id, e)
            results[item_id] = ClassificationResult(
                relevance="maybe", confidence=0.3, reasons=[f"Classification error: {str(e)[:100]}"],
            )

    return results


# ── Batch summarization ─────────────────────────────────────


def batch_summarize(
    items: list[dict],
    tracker: CostTracker | None = None,
) -> dict[str, SummaryResult]:
    """Summarize multiple documents in batched LLM calls.

    Returns: Dict mapping item id (str) → SummaryResult
    """
    if not items:
        return {}

    results: dict[str, SummaryResult] = {}
    batch_size = max(1, settings.openai.max_batch_size // 2)

    for batch_start in range(0, len(items), batch_size):
        batch = items[batch_start : batch_start + batch_size]
        batch_results = _summarize_batch(batch, tracker)
        results.update(batch_results)

    return results


def _summarize_batch(
    batch: list[dict],
    tracker: CostTracker | None,
) -> dict[str, SummaryResult]:
    docs_for_prompt = []
    for item in batch:
        docs_for_prompt.append({
            "id": str(item.get("id", item.get("url_hash", ""))),
            "title": item.get("title", "Unknown"),
            "source": item.get("source_name", item.get("source", "Unknown")),
            "doc_type": item.get("doc_type", "Unknown"),
            "date": str(item.get("published_at", item.get("date", "Unknown"))),
            "issuing_entity": item.get("issuing_entity", ""),
            "text": (item.get("text", ""))[:MAX_SUMMARY_TEXT],
        })

    system = BATCH_SUMMARIZER_SYSTEM
    user = BATCH_SUMMARIZER_USER.format(
        documents_json=json.dumps(docs_for_prompt, ensure_ascii=False, indent=1),
    )

    max_tokens = min(8192, len(batch) * 500 + 200)
    model = settings.openai.summarize_model

    try:
        raw = _chat(system, user, max_tokens=max_tokens, model=model, tracker=tracker)
        parsed = _parse_json_with_retry(
            raw, BatchSummaryResult, system, user, model=model, tracker=tracker,
        )

        results: dict[str, SummaryResult] = {}
        for item_result in parsed.items:
            results[item_result.id] = SummaryResult(
                headline=item_result.headline,
                summary_bullets=item_result.summary_bullets,
                why_it_matters=item_result.why_it_matters,
                tags=item_result.tags,
                entities=item_result.entities,
                geography=item_result.geography,
                effective_date=item_result.effective_date,
            )
        return results
    except Exception as e:
        logger.warning("Batch summarization failed, falling back to individual calls: %s", e)
        return _summarize_individually(batch, tracker)


def _summarize_individually(
    batch: list[dict],
    tracker: CostTracker | None,
) -> dict[str, SummaryResult]:
    results: dict[str, SummaryResult] = {}
    model = settings.openai.summarize_model

    for item in batch:
        item_id = str(item.get("id", item.get("url_hash", "")))
        try:
            system = SUMMARIZER_SYSTEM
            user = SUMMARIZER_USER.format(
                title=item.get("title", "Unknown"),
                source=item.get("source_name", item.get("source", "Unknown")),
                doc_type=item.get("doc_type", "Unknown"),
                date=str(item.get("published_at", item.get("date", "Unknown"))),
                issuing_entity=item.get("issuing_entity", "Unknown"),
                text=(item.get("text", ""))[:MAX_SUMMARY_TEXT],
            )
            raw = _chat(system, user, max_tokens=2000, model=model, tracker=tracker)
            result = _parse_json_with_retry(
                raw, SummaryResult, system, user, model=model, tracker=tracker,
            )
            results[item_id] = result
        except Exception as e:
            logger.warning("Individual summarization failed for %s: %s", item_id, e)

    return results


# ── Single-item wrappers (backward compatibility) ───────────


def classify(
    title: str,
    text: str,
    source: str = "",
    doc_type: str = "",
    date: str = "",
    issuing_entity: str = "",
    feedback_labels: list[dict] | None = None,
    tracker: CostTracker | None = None,
) -> ClassificationResult:
    """Classify a single document (wraps batch_classify)."""
    item = {
        "id": "single", "title": title, "snippet": text,
        "source_name": source, "doc_type": doc_type, "date": date,
        "issuing_entity": issuing_entity,
    }
    results = batch_classify([item], feedback_labels=feedback_labels, tracker=tracker)
    return results.get("single", ClassificationResult(
        relevance="maybe", confidence=0.3, reasons=["Fallback"],
    ))


def summarize(
    title: str,
    text: str,
    source: str = "",
    doc_type: str = "",
    date: str = "",
    issuing_entity: str = "",
    tracker: CostTracker | None = None,
) -> SummaryResult:
    """Summarize a single document (wraps batch_summarize)."""
    item = {
        "id": "single", "title": title, "text": text,
        "source_name": source, "doc_type": doc_type, "date": date,
        "issuing_entity": issuing_entity,
    }
    results = batch_summarize([item], tracker=tracker)
    return results.get("single", SummaryResult(
        headline=title, summary_bullets=["Error during summarization"],
        why_it_matters="", tags=[], entities=[], geography=[],
    ))


# ── Embeddings (always batched) ─────────────────────────────


@retry(
    stop=stop_after_attempt(settings.openai.max_retries),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
def get_embeddings(
    texts: list[str],
    tracker: CostTracker | None = None,
) -> list[list[float]]:
    """Get embeddings for a batch of texts."""
    client = _get_client()
    truncated = [t[:8000] for t in texts]
    model = settings.openai.embedding_model
    resp = client.embeddings.create(model=model, input=truncated)
    if tracker and resp.usage:
        tracker.record(model, resp.usage.prompt_tokens, 0)
    return [item.embedding for item in resp.data]


def get_embedding(text: str, tracker: CostTracker | None = None) -> list[float]:
    """Get embedding for a single text."""
    return get_embeddings([text], tracker=tracker)[0]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    va = np.array(a)
    vb = np.array(b)
    dot = np.dot(va, vb)
    norm = np.linalg.norm(va) * np.linalg.norm(vb)
    if norm == 0:
        return 0.0
    return float(dot / norm)
