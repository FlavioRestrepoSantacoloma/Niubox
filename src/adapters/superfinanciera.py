"""Superintendencia Financiera adapter – requires Playwright for year navigation."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from src.adapters.base import BaseAdapter, ScrapedDocument

logger = logging.getLogger(__name__)

URLS = [
    (
        "https://www.superfinanciera.gov.co/publicaciones/10082380/normativaproyectos-de-normatividadproyectos-de-norma-10082380/",
        "Proyecto normativo / Borrador",
    ),
    (
        "https://www.superfinanciera.gov.co/publicaciones/20149/normativanormativa-generalcirculares-externas-cartas-circulares-y-resoluciones-desde-el-ano-20149/",
        "Circular / Carta circular",
    ),
]


class SuperfinancieraAdapter(BaseAdapter):
    name = "superfinanciera"
    source_type = "regulatory"
    requires_playwright = True

    def get_urls(self) -> list[str]:
        return [u[0] for u in URLS]

    def fetch_documents(self) -> list[ScrapedDocument]:
        from playwright.sync_api import sync_playwright

        docs: list[ScrapedDocument] = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.set_default_timeout(30000)

                for url, doc_type in URLS:
                    try:
                        page.goto(url, wait_until="networkidle")

                        # Navigate to most recent year >= 2026
                        year_links = page.query_selector_all("a")
                        for link in year_links:
                            text = (link.inner_text() or "").strip()
                            if re.match(r"^202[6-9]$|^20[3-9]\d$", text):
                                link.click()
                                page.wait_for_load_state("networkidle")
                                break

                        # Extract document links
                        all_links = page.query_selector_all("a[href]")
                        for link in all_links:
                            href = link.get_attribute("href") or ""
                            text = (link.inner_text() or "").strip()
                            if not text or len(text) < 5:
                                continue
                            if not href.startswith("http"):
                                if href.startswith("/"):
                                    href = f"https://www.superfinanciera.gov.co{href}"
                                else:
                                    continue

                            if href.endswith(".pdf") or any(
                                kw in text.lower()
                                for kw in ["circular", "resoluc", "proyecto", "carta"]
                            ):
                                pub_date = _try_date(text)
                                docs.append(ScrapedDocument(
                                    title=text[:300],
                                    url=href,
                                    published_at=pub_date,
                                    doc_type=doc_type,
                                    issuing_entity="Superintendencia Financiera",
                                    source_name="superfinanciera",
                                ))

                    except Exception as e:
                        logger.warning("SuperFinanciera error on %s: %s", url, e)

                browser.close()

        except Exception as e:
            logger.error("SuperFinanciera adapter error: %s", e)

        logger.info("SuperFinanciera: found %d documents", len(docs))
        return docs


def _try_date(text: str) -> datetime | None:
    from dateutil import parser
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        try:
            return parser.parse(match.group())
        except ValueError:
            pass
    match = re.search(r"(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})", text)
    if match:
        months_es = {
            "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
            "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
        }
        day, month_name, year = int(match.group(1)), match.group(2).lower(), int(match.group(3))
        month = months_es.get(month_name)
        if month:
            try:
                return datetime(year, month, day)
            except ValueError:
                pass
    return None
