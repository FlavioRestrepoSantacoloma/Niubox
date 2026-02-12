"""OpenAI provider – classification, summarization, and embeddings."""
from __future__ import annotations

import json
import logging
from typing import Any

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


# ── Pydantic schemas for strict validation ──────────────────


class ClassificationResult(BaseModel):
    relevance: str = Field(pattern=r"^(relevant|maybe|not_relevant)$")
    confidence: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)
    matched_topics: list[str] = Field(default_factory=list)
    matched_entities: list[str] = Field(default_factory=list)


class SummaryResult(BaseModel):
    headline: str
    summary_bullets: list[str] = Field(min_length=1)
    why_it_matters: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    geography: list[str] = Field(default_factory=list)
    effective_date: str | None = None


# ── Prompt templates ────────────────────────────────────────

CLASSIFIER_SYSTEM = """You are a legal/regulatory relevance classifier for NIUBOX, a Colombian law firm
specializing in digital business, tech regulation, data privacy, cybersecurity, telecom,
competition, consumer protection, IP, fintech, mobility/transport, health regulation, and labor regulation.

Classify the document's relevance to NIUBOX's practice areas and clients. Prioritize:
- Impacts on compliance/operations of digital/tech businesses and regulated markets
- New obligations, sanctions, licensing, reporting requirements
- Enforcement priorities and precedents
- Public consultations that may affect tech/digital sectors

Available topic tags:
{tags}

Return ONLY a JSON object (no markdown, no explanation) with this exact schema:
{{
  "relevance": "relevant" | "maybe" | "not_relevant",
  "confidence": 0.0-1.0,
  "reasons": ["reason1", ...],
  "matched_topics": ["topic1", ...],
  "matched_entities": ["entity1", ...]
}}"""

CLASSIFIER_USER = """Document metadata:
- Title: {title}
- Source: {source}
- Doc type: {doc_type}
- Date: {date}
- Issuing entity: {issuing_entity}

Text (first ~2000 chars):
{text}

{feedback_examples}

Classify this document's relevance to NIUBOX's practice areas."""

SUMMARIZER_SYSTEM = """You are a legal/regulatory summarizer for NIUBOX. Given a document,
produce a structured summary in Spanish. Focus on actionable intelligence for
digital/tech businesses and regulated sectors in Colombia.

Return ONLY a JSON object (no markdown, no explanation) with this exact schema:
{{
  "headline": "concise headline in Spanish",
  "summary_bullets": ["bullet1", "bullet2", ...],
  "why_it_matters": "why this matters for NIUBOX clients",
  "tags": ["tag1", "tag2", ...],
  "entities": ["entity1", ...],
  "geography": ["Colombia", ...],
  "effective_date": "YYYY-MM-DD or null"
}}"""

SUMMARIZER_USER = """Document metadata:
- Title: {title}
- Source: {source}
- Doc type: {doc_type}
- Date: {date}
- Issuing entity: {issuing_entity}

Full text:
{text}

Summarize this document for NIUBOX's clients."""

REPAIR_PROMPT = """The following JSON was invalid. Fix it to match the required schema exactly.
Only return the corrected JSON, nothing else.

Invalid JSON:
{bad_json}

Error: {error}

Required schema fields: {schema_fields}"""


# ── Core functions ──────────────────────────────────────────


def _chat(system: str, user: str, max_tokens: int = 1500) -> str:
    """Send a chat completion request and return the response text."""
    client = _get_client()
    resp = client.chat.completions.create(
        model=settings.openai.model,
        temperature=settings.openai.temperature,
        max_tokens=max_tokens,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    return resp.choices[0].message.content.strip()


def _parse_json_with_retry(
    raw: str, schema_cls: type[BaseModel], system: str, user: str, max_retries: int = 2
) -> BaseModel:
    """Parse JSON output from LLM, retry with repair prompt if invalid."""
    for attempt in range(max_retries + 1):
        # Strip markdown code fences if present
        text = raw.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            lines = [l for l in lines if not l.strip().startswith("```")]
            text = "\n".join(lines)

        try:
            data = json.loads(text)
            return schema_cls(**data)
        except (json.JSONDecodeError, ValidationError) as exc:
            error_msg = str(exc)
            logger.warning("JSON parse attempt %d failed: %s", attempt + 1, error_msg)
            if attempt < max_retries:
                repair_user = REPAIR_PROMPT.format(
                    bad_json=text[:2000],
                    error=error_msg[:500],
                    schema_fields=", ".join(schema_cls.model_fields.keys()),
                )
                raw = _chat("Fix this JSON.", repair_user)
            else:
                raise ValueError(f"Failed to parse LLM output after {max_retries + 1} attempts: {error_msg}") from exc

    raise RuntimeError("Unreachable")


def _build_feedback_examples(feedback_labels: list[dict] | None) -> str:
    """Build few-shot examples from human feedback for the classifier."""
    if not feedback_labels:
        return ""
    lines = ["Previous human classifications (use as guidance):"]
    for fb in feedback_labels[:5]:
        lines.append(f'- "{fb.get("title", "")}" → {fb.get("label", "")}')
    return "\n".join(lines)


@retry(
    stop=stop_after_attempt(settings.openai.max_retries),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
def classify(
    title: str,
    text: str,
    source: str = "",
    doc_type: str = "",
    date: str = "",
    issuing_entity: str = "",
    feedback_labels: list[dict] | None = None,
) -> ClassificationResult:
    """Classify a document's relevance using ChatGPT."""
    system = CLASSIFIER_SYSTEM.format(tags="\n".join(f"- {t}" for t in RELEVANCE_TAGS))
    user = CLASSIFIER_USER.format(
        title=title or "Unknown",
        source=source or "Unknown",
        doc_type=doc_type or "Unknown",
        date=date or "Unknown",
        issuing_entity=issuing_entity or "Unknown",
        text=text[:2000],
        feedback_examples=_build_feedback_examples(feedback_labels),
    )
    raw = _chat(system, user)
    return _parse_json_with_retry(raw, ClassificationResult, system, user)


@retry(
    stop=stop_after_attempt(settings.openai.max_retries),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
def summarize(
    title: str,
    text: str,
    source: str = "",
    doc_type: str = "",
    date: str = "",
    issuing_entity: str = "",
) -> SummaryResult:
    """Summarize and tag a document using ChatGPT."""
    system = SUMMARIZER_SYSTEM
    user = SUMMARIZER_USER.format(
        title=title or "Unknown",
        source=source or "Unknown",
        doc_type=doc_type or "Unknown",
        date=date or "Unknown",
        issuing_entity=issuing_entity or "Unknown",
        text=text[:MAX_SUMMARY_TEXT],
    )
    raw = _chat(system, user, max_tokens=2000)
    return _parse_json_with_retry(raw, SummaryResult, system, user)


MAX_SUMMARY_TEXT = 6000


@retry(
    stop=stop_after_attempt(settings.openai.max_retries),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
def get_embeddings(texts: list[str]) -> list[list[float]]:
    """Get embeddings for a batch of texts using OpenAI embeddings API."""
    client = _get_client()
    # Truncate texts to embedding model limits
    truncated = [t[:8000] for t in texts]
    resp = client.embeddings.create(
        model=settings.openai.embedding_model,
        input=truncated,
    )
    return [item.embedding for item in resp.data]


def get_embedding(text: str) -> list[float]:
    """Get embedding for a single text."""
    return get_embeddings([text])[0]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    va = np.array(a)
    vb = np.array(b)
    dot = np.dot(va, vb)
    norm = np.linalg.norm(va) * np.linalg.norm(vb)
    if norm == 0:
        return 0.0
    return float(dot / norm)
