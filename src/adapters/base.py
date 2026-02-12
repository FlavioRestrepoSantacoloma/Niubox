"""Base adapter interface for regulatory source scrapers."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ScrapedDocument:
    """Represents a document discovered by a source adapter."""
    title: str
    url: str
    published_at: datetime | None = None
    doc_type: str = ""
    issuing_entity: str = ""
    source_name: str = ""
    text: str = ""
    snippet: str = ""
    external_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseAdapter(ABC):
    """Abstract base class for regulatory source adapters."""

    name: str = "base"
    source_type: str = "regulatory"
    enabled: bool = True
    requires_playwright: bool = False

    @abstractmethod
    def fetch_documents(self) -> list[ScrapedDocument]:
        """Fetch and return a list of documents from the source.

        Implementations should:
        - Fetch the source page(s)
        - Extract document metadata and text
        - Return ScrapedDocument instances

        Date filtering (freshness) is handled by the pipeline, not the adapter,
        but adapters should try to focus on recent content.
        """
        ...

    def health_check(self) -> bool:
        """Check if the source is reachable. Default returns True."""
        try:
            from src.core.fetch import fetch_url
            # Try to reach the first URL
            urls = self.get_urls()
            if urls:
                fetch_url(urls[0], timeout=15)
            return True
        except Exception as e:
            logger.warning("Health check failed for %s: %s", self.name, e)
            return False

    def get_urls(self) -> list[str]:
        """Return the URLs this adapter scrapes (for health monitoring)."""
        return []


class PlaceholderAdapter(BaseAdapter):
    """Placeholder for sources that are not yet available / implemented."""

    def __init__(self, name: str, issuing_entity: str = "", urls: list[str] | None = None):
        self.name = name
        self.issuing_entity = issuing_entity
        self._urls = urls or []
        self.enabled = False

    def fetch_documents(self) -> list[ScrapedDocument]:
        logger.info("Placeholder adapter '%s' – skipping (not implemented or disabled)", self.name)
        return []

    def get_urls(self) -> list[str]:
        return self._urls
