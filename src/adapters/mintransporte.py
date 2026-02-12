"""Ministerio de Transporte adapter – HTML scraping with BeautifulSoup."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from src.adapters.base import BaseAdapter, ScrapedDocument
from src.core.fetch import fetch_url

logger = logging.getLogger(__name__)

URLS = [
    ("https://mintransporte.gov.co/documentos/13/decretos/", "Decreto"),
    ("https://mintransporte.gov.co/documentos/11/circulares/", "Circular / Carta circular"),
    ("https://mintransporte.gov.co/normatividad/actos/", "Acto administrativo"),
    ("https://mintransporte.gov.co/normatividad/proyectos/", "Proyecto normativo / Borrador"),
]


class MintransporteAdapter(BaseAdapter):
    name = "mintransporte"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [u[0] for u in URLS]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        for url, doc_type in URLS:
            try:
                resp = fetch_url(url)
                soup = BeautifulSoup(resp.text, "lxml")
                docs.extend(_parse_document_list(soup, url, doc_type))
            except Exception as e:
                logger.warning("MinTransporte error fetching %s: %s", url, e)

        logger.info("MinTransporte: found %d documents", len(docs))
        return docs


def _parse_document_list(soup: BeautifulSoup, base_url: str, doc_type: str) -> list[ScrapedDocument]:
    """Parse a MinTransporte document listing page."""
    docs: list[ScrapedDocument] = []
    from urllib.parse import urljoin

    # Common patterns: tables with document rows, or list items with links
    rows = soup.select("table tbody tr") or soup.select(".document-item, .list-group-item, article")

    if not rows:
        # Fallback: look for any meaningful links
        rows = soup.select("a[href]")
        for link in rows:
            href = link.get("href", "")
            text = link.get_text(strip=True)
            if not text or len(text) < 10:
                continue
            if any(kw in text.lower() for kw in ["decreto", "circular", "resoluc", "acto", "proyecto"]):
                full_url = urljoin(base_url, href)
                pub_date = _try_extract_date(text)
                docs.append(ScrapedDocument(
                    title=text[:300],
                    url=full_url,
                    published_at=pub_date,
                    doc_type=doc_type,
                    issuing_entity="Ministerio de Transporte",
                    source_name="mintransporte",
                ))
        return docs

    for row in rows:
        link = row.select_one("a[href]")
        if not link:
            continue
        href = link.get("href", "")
        text = link.get_text(strip=True) or row.get_text(strip=True)
        if not text or len(text) < 5:
            continue

        full_url = urljoin(base_url, href)

        # Try to find date in the row
        date_cell = row.select_one("td:nth-of-type(2), .date, time")
        pub_date = None
        if date_cell:
            pub_date = _try_extract_date(date_cell.get_text(strip=True))
        if not pub_date:
            pub_date = _try_extract_date(text)

        docs.append(ScrapedDocument(
            title=text[:300],
            url=full_url,
            published_at=pub_date,
            doc_type=doc_type,
            issuing_entity="Ministerio de Transporte",
            source_name="mintransporte",
        ))

    return docs


def _try_extract_date(text: str) -> datetime | None:
    """Try to extract a date from text."""
    from dateutil import parser
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        try:
            return parser.parse(match.group())
        except ValueError:
            pass
    match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if match:
        try:
            return datetime(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        except ValueError:
            pass
    return None
