"""SuperSalud adapter."""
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
    (
        "https://docs.supersalud.gov.co/PortalWeb/Juridica/Resoluciones/Forms/actualizacion.aspx?Mobile=0",
        "Resolución",
    ),
    (
        "https://docs.supersalud.gov.co/PortalWeb/Juridica/CircularesExterna/Forms/actualizacion.aspx?Mobile=0",
        "Circular / Carta circular",
    ),
]


class SupersaludAdapter(BaseAdapter):
    name = "supersalud"
    source_type = "regulatory"

    def get_urls(self) -> list[str]:
        return [u[0] for u in URLS]

    def fetch_documents(self) -> list[ScrapedDocument]:
        docs: list[ScrapedDocument] = []

        for url, doc_type in URLS:
            try:
                resp = fetch_url(url)
                soup = BeautifulSoup(resp.text, "lxml")

                # SharePoint-style listing – look for document links in table rows
                for row in soup.select("tr"):
                    cells = row.select("td")
                    if len(cells) < 2:
                        continue

                    link = row.select_one("a[href]")
                    if not link:
                        continue

                    href = link.get("href", "")
                    text = link.get_text(strip=True)
                    if not text:
                        continue

                    full_url = urljoin(url, href)

                    # Try to find date in cells
                    pub_date = None
                    for cell in cells:
                        cell_text = cell.get_text(strip=True)
                        match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", cell_text)
                        if match:
                            try:
                                pub_date = datetime(
                                    int(match.group(3)), int(match.group(2)), int(match.group(1))
                                )
                                break
                            except ValueError:
                                pass

                    docs.append(ScrapedDocument(
                        title=text[:300],
                        url=full_url,
                        published_at=pub_date,
                        doc_type=doc_type,
                        issuing_entity="SuperSalud",
                        source_name="supersalud",
                    ))

            except Exception as e:
                logger.warning("SuperSalud error fetching %s: %s", url, e)

        logger.info("SuperSalud: found %d documents", len(docs))
        return docs
