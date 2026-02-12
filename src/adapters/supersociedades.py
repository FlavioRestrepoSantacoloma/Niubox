"""Supersociedades adapter."""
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
    ("https://www.supersociedades.gov.co/es/web/nuestra-entidad/proyectos-de-normativa", "Proyecto normativo / Borrador"),
    ("https://www.supersociedades.gov.co/es/web/nuestra-entidad/normativa?id=1256466", "Acto administrativo"),
]


class SupersociedadesAdapter(BaseAdapter):
    name = "supersociedades"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [u[0] for u in URLS]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        for url, doc_type in URLS:
            try:
                resp = fetch_url(url)
                soup = BeautifulSoup(resp.text, "lxml")

                for link in soup.select("a[href]"):
                    href = link.get("href", "")
                    text = link.get_text(strip=True)
                    if not text or len(text) < 5:
                        continue
                    if href.endswith(".pdf") or any(
                        kw in text.lower() for kw in ["decreto", "resoluc", "circular", "proyecto", "normativ"]
                    ):
                        full_url = urljoin(url, href)
                        pub_date = _try_date(text)
                        docs.append(ScrapedDocument(
                            title=text[:300],
                            url=full_url,
                            published_at=pub_date,
                            doc_type=doc_type,
                            issuing_entity="Supersociedades",
                            source_name="supersociedades",
                        ))

            except Exception as e:
                logger.warning("Supersociedades error fetching %s: %s", url, e)

        logger.info("Supersociedades: found %d documents", len(docs))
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
