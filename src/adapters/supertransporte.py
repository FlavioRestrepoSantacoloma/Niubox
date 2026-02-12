"""SuperTransporte adapter."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup

from src.adapters.base import BaseAdapter, ScrapedDocument
from src.core.fetch import fetch_url

logger = logging.getLogger(__name__)

CURRENT_YEAR = 2026  # Dynamic: always use newest available year >= 2026


class SupertransporteAdapter(BaseAdapter):
    name = "supertransporte"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [
            f"https://www.supertransporte.gov.co/index.php/resoluciones-generales/{CURRENT_YEAR}/",
            "https://www.supertransporte.gov.co/index.php/participacion-ciudadana/",
        ]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        # Resoluciones
        for year in range(CURRENT_YEAR + 1, CURRENT_YEAR - 1, -1):
            url = f"https://www.supertransporte.gov.co/index.php/resoluciones-generales/{year}/"
            try:
                resp = fetch_url(url)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "lxml")
                    docs.extend(_parse_page(soup, url, "Resolución", "SuperTransporte"))
                    break  # Found valid year
            except Exception as e:
                logger.debug("SuperTransporte year %d not available: %s", year, e)

        # Participación ciudadana
        try:
            url = "https://www.supertransporte.gov.co/index.php/participacion-ciudadana/"
            resp = fetch_url(url)
            soup = BeautifulSoup(resp.text, "lxml")
            docs.extend(_parse_page(soup, url, "Participación ciudadana / consultas públicas", "SuperTransporte"))
        except Exception as e:
            logger.warning("SuperTransporte participación error: %s", e)

        logger.info("SuperTransporte: found %d documents", len(docs))
        return docs


def _parse_page(soup: BeautifulSoup, base_url: str, doc_type: str, entity: str) -> list[ScrapedDocument]:
    """Extract documents from a SuperTransporte page."""
    from urllib.parse import urljoin
    docs: list[ScrapedDocument] = []

    for link in soup.select("a[href]"):
        href = link.get("href", "")
        text = link.get_text(strip=True)
        if not text or len(text) < 5:
            continue
        if href.endswith(".pdf") or any(kw in text.lower() for kw in ["resolución", "circular", "participación", "consulta"]):
            full_url = urljoin(base_url, href)
            date_match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
            pub_date = None
            if date_match:
                try:
                    pub_date = datetime(int(date_match.group(3)), int(date_match.group(2)), int(date_match.group(1)))
                except ValueError:
                    pass
            docs.append(ScrapedDocument(
                title=text[:300],
                url=full_url,
                published_at=pub_date,
                doc_type=doc_type,
                issuing_entity=entity,
                source_name="supertransporte",
            ))

    return docs
