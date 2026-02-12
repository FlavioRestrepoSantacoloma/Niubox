"""Ministerio de Vivienda adapter."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.adapters.base import BaseAdapter, ScrapedDocument
from src.core.fetch import fetch_url

logger = logging.getLogger(__name__)

BASE_URL = "https://minvivienda.gov.co/normativa"


class MinviviendaAdapter(BaseAdapter):
    name = "minvivienda"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [BASE_URL]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        try:
            resp = fetch_url(BASE_URL)
            soup = BeautifulSoup(resp.text, "lxml")

            # Find category links on the normativa page
            category_links = []
            for link in soup.select("a[href]"):
                href = link.get("href", "")
                text = link.get_text(strip=True)
                if any(kw in text.lower() for kw in ["decreto", "resoluc", "circular", "directiva", "normativ"]):
                    full_url = urljoin(BASE_URL, href)
                    category_links.append((full_url, text))

            # Visit each category page
            for cat_url, cat_name in category_links:
                try:
                    resp2 = fetch_url(cat_url)
                    soup2 = BeautifulSoup(resp2.text, "lxml")
                    docs.extend(_parse_category_page(soup2, cat_url, cat_name))
                except Exception as e:
                    logger.warning("MinVivienda error on %s: %s", cat_url, e)

        except Exception as e:
            logger.warning("MinVivienda error: %s", e)

        logger.info("MinVivienda: found %d documents", len(docs))
        return docs


def _parse_category_page(soup: BeautifulSoup, base_url: str, category: str) -> list[ScrapedDocument]:
    docs: list[ScrapedDocument] = []
    doc_type = _infer_doc_type(category)

    for link in soup.select("a[href]"):
        href = link.get("href", "")
        text = link.get_text(strip=True)
        if not text or len(text) < 5:
            continue
        if href.endswith(".pdf") or any(kw in text.lower() for kw in ["decreto", "resoluc", "circular", "acto"]):
            full_url = urljoin(base_url, href)
            pub_date = _try_extract_date(text)
            docs.append(ScrapedDocument(
                title=text[:300],
                url=full_url,
                published_at=pub_date,
                doc_type=doc_type,
                issuing_entity="Ministerio de Vivienda",
                source_name="minvivienda",
            ))

    return docs


def _infer_doc_type(category: str) -> str:
    lower = category.lower()
    if "decreto" in lower:
        return "Decreto"
    if "resoluc" in lower:
        return "Resolución"
    if "circular" in lower:
        return "Circular / Carta circular"
    return "Acto administrativo"


def _try_extract_date(text: str) -> datetime | None:
    from dateutil import parser
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        try:
            return parser.parse(match.group())
        except ValueError:
            pass
    return None
