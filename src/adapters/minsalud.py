"""Ministerio de Salud adapter."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.adapters.base import BaseAdapter, ScrapedDocument
from src.core.fetch import fetch_url

logger = logging.getLogger(__name__)

URLS = [
    ("https://www.minsalud.gov.co/Normativa/Paginas/actos-administrativos.aspx", "Acto administrativo"),
    ("https://www.minsalud.gov.co/Normativa/Paginas/Proyectos-de-actos-administrativos.aspx", "Proyecto normativo / Borrador"),
]


class MinsaludAdapter(BaseAdapter):
    name = "minsalud"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [u[0] for u in URLS]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        for url, doc_type in URLS:
            try:
                resp = fetch_url(url)
                soup = BeautifulSoup(resp.text, "lxml")

                # Find sub-category links
                category_links = []
                for link in soup.select("a[href]"):
                    href = link.get("href", "")
                    text = link.get_text(strip=True)
                    if any(kw in text.lower() for kw in [
                        "decreto", "resoluc", "circular", "acto", "proyecto",
                    ]):
                        full_url = urljoin(url, href)
                        category_links.append((full_url, doc_type))

                # If we found sub-categories, visit them
                if category_links:
                    for cat_url, dt in category_links[:10]:
                        try:
                            resp2 = fetch_url(cat_url)
                            soup2 = BeautifulSoup(resp2.text, "lxml")
                            docs.extend(_parse_doc_list(soup2, cat_url, dt))
                        except Exception as e:
                            logger.debug("MinSalud sub-page error %s: %s", cat_url, e)
                else:
                    # Parse the page directly
                    docs.extend(_parse_doc_list(soup, url, doc_type))

            except Exception as e:
                logger.warning("MinSalud error fetching %s: %s", url, e)

        logger.info("MinSalud: found %d documents", len(docs))
        return docs


def _parse_doc_list(soup: BeautifulSoup, base_url: str, doc_type: str) -> list[ScrapedDocument]:
    docs: list[ScrapedDocument] = []

    for link in soup.select("a[href]"):
        href = link.get("href", "")
        text = link.get_text(strip=True)
        if not text or len(text) < 5:
            continue
        if href.endswith(".pdf") or any(kw in text.lower() for kw in ["decreto", "resoluc", "circular", "acto", "proyecto"]):
            full_url = urljoin(base_url, href)
            pub_date = _try_date(text)
            docs.append(ScrapedDocument(
                title=text[:300],
                url=full_url,
                published_at=pub_date,
                doc_type=doc_type,
                issuing_entity="Ministerio de Salud",
                source_name="minsalud",
            ))

    return docs


def _try_date(text: str) -> datetime | None:
    from dateutil import parser
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        try:
            return parser.parse(match.group())
        except ValueError:
            pass
    return None
