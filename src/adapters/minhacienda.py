"""Ministerio de Hacienda adapter."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from src.adapters.base import BaseAdapter, ScrapedDocument
from src.core.fetch import fetch_url

logger = logging.getLogger(__name__)

URLS = [
    ("https://www.minhacienda.gov.co/normativa/proyectos-de-decretos/2026", "Proyecto normativo / Borrador"),
    ("https://www.minhacienda.gov.co/decretos-2026", "Decreto"),
]


class MinhaciendaAdapter(BaseAdapter):
    name = "minhacienda"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [u[0] for u in URLS]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        for url, doc_type in URLS:
            try:
                resp = fetch_url(url)
                soup = BeautifulSoup(resp.text, "lxml")
                docs.extend(_parse_page(soup, url, doc_type))
            except Exception as e:
                logger.warning("MinHacienda error fetching %s: %s", url, e)

        logger.info("MinHacienda: found %d documents", len(docs))
        return docs


def _parse_page(soup: BeautifulSoup, base_url: str, doc_type: str) -> list[ScrapedDocument]:
    from urllib.parse import urljoin
    docs: list[ScrapedDocument] = []

    for link in soup.select("a[href]"):
        href = link.get("href", "")
        text = link.get_text(strip=True)
        if not text or len(text) < 5:
            continue
        if href.endswith(".pdf") or any(kw in text.lower() for kw in ["decreto", "proyecto", "resoluc"]):
            full_url = urljoin(base_url, href)
            pub_date = _try_extract_date(text)
            docs.append(ScrapedDocument(
                title=text[:300],
                url=full_url,
                published_at=pub_date,
                doc_type=doc_type,
                issuing_entity="Ministerio de Hacienda",
                source_name="minhacienda",
            ))

    return docs


def _try_extract_date(text: str) -> datetime | None:
    from dateutil import parser
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        try:
            return parser.parse(match.group())
        except ValueError:
            pass
    return None
