"""DAPRE (Presidencia) adapter – requires Playwright for click navigation."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from src.adapters.base import BaseAdapter, ScrapedDocument

logger = logging.getLogger(__name__)

BASE_URL = "https://dapre.presidencia.gov.co/normativa/Paginas/dapre.aspx"


class DapreAdapter(BaseAdapter):
    name = "dapre"
    source_type = "regulatory"
    requires_playwright = True

    def get_urls(self) -> list[str]:
        return [BASE_URL]

    def fetch_documents(self) -> list[ScrapedDocument]:
        """Navigate DAPRE site: click decretos column for >=2026, then most recent month."""
        from playwright.sync_api import sync_playwright

        docs: list[ScrapedDocument] = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.set_default_timeout(30000)
                page.goto(BASE_URL, wait_until="networkidle")

                # Look for year links >= 2026
                year_links = page.query_selector_all("a")
                target_year_link = None
                for link in year_links:
                    text = (link.inner_text() or "").strip()
                    if re.match(r"^202[6-9]$|^20[3-9]\d$", text):
                        target_year_link = link
                        break

                if not target_year_link:
                    # Try clicking on "Decretos" column directly
                    decreto_links = page.query_selector_all("a:has-text('Decreto'), a:has-text('decreto')")
                    if decreto_links:
                        target_year_link = decreto_links[0]

                if target_year_link:
                    target_year_link.click()
                    page.wait_for_load_state("networkidle")

                    # Now look for the most recent month
                    month_links = page.query_selector_all("a")
                    month_candidates = []
                    for link in month_links:
                        text = (link.inner_text() or "").strip().lower()
                        if any(m in text for m in [
                            "enero", "febrero", "marzo", "abril", "mayo", "junio",
                            "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
                        ]):
                            month_candidates.append(link)

                    if month_candidates:
                        # Click last (most recent) month
                        month_candidates[-1].click()
                        page.wait_for_load_state("networkidle")

                # Extract document links from the current page
                all_links = page.query_selector_all("a[href]")
                for link in all_links:
                    href = link.get_attribute("href") or ""
                    text = (link.inner_text() or "").strip()

                    if not text or len(text) < 5:
                        continue
                    if not href.startswith("http"):
                        href = f"https://dapre.presidencia.gov.co{href}" if href.startswith("/") else ""
                    if not href:
                        continue

                    # Look for decreto-like links
                    is_decreto = bool(re.search(r"decreto|resoluc|circular", text, re.IGNORECASE))
                    if is_decreto or "decreto" in href.lower():
                        pub_date = _extract_date(text)
                        docs.append(ScrapedDocument(
                            title=text[:300],
                            url=href,
                            published_at=pub_date,
                            doc_type="Decreto",
                            issuing_entity="DAPRE – Presidencia",
                            source_name="dapre",
                        ))

                browser.close()

        except Exception as e:
            logger.error("DAPRE adapter error: %s", e)

        logger.info("DAPRE: found %d documents", len(docs))
        return docs


def _extract_date(text: str) -> datetime | None:
    """Try to extract a date from text."""
    from dateutil import parser
    # Look for patterns like "DD de MES de YYYY" or "YYYY-MM-DD"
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
        day = int(match.group(1))
        month_name = match.group(2).lower()
        year = int(match.group(3))
        month = months_es.get(month_name)
        if month:
            try:
                return datetime(year, month, day)
            except ValueError:
                pass
    return None
