"""Text extraction from HTML and PDF documents."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from bs4 import BeautifulSoup
from readability import Document

logger = logging.getLogger(__name__)

# Maximum text length to store / pass to LLM
MAX_TEXT_LENGTH = 8000
SNIPPET_LENGTH = 2000


def extract_html(html: str, url: str = "") -> dict:
    """Extract readable text, title, and published date from HTML.

    Returns: {"title": str, "text": str, "snippet": str, "published_at": datetime|None}
    """
    doc = Document(html, url=url)
    title = doc.title() or ""
    content_html = doc.summary()
    soup = BeautifulSoup(content_html, "lxml")
    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text[:MAX_TEXT_LENGTH]

    # Try to extract published date from HTML meta tags
    full_soup = BeautifulSoup(html, "lxml")
    published_at = _extract_date_from_meta(full_soup)

    return {
        "title": title.strip(),
        "text": text,
        "snippet": text[:SNIPPET_LENGTH],
        "published_at": published_at,
    }


def extract_pdf(pdf_bytes: bytes) -> dict:
    """Extract text from PDF bytes using PyMuPDF.

    Returns: {"title": str, "text": str, "snippet": str}
    """
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages_text = []
    for page in doc:
        pages_text.append(page.get_text())
    doc.close()

    text = "\n\n".join(pages_text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text[:MAX_TEXT_LENGTH]

    # Try to get title from first non-empty line
    title = ""
    for line in text.split("\n"):
        line = line.strip()
        if len(line) > 10:
            title = line[:200]
            break

    return {
        "title": title,
        "text": text,
        "snippet": text[:SNIPPET_LENGTH],
    }


def _extract_date_from_meta(soup: BeautifulSoup) -> datetime | None:
    """Try extracting publication date from common meta tags."""
    date_attrs = [
        ("meta", {"property": "article:published_time"}),
        ("meta", {"name": "date"}),
        ("meta", {"name": "pubdate"}),
        ("meta", {"name": "DC.date.issued"}),
        ("meta", {"property": "og:article:published_time"}),
        ("time", {"itemprop": "datePublished"}),
    ]
    for tag_name, attrs in date_attrs:
        tag = soup.find(tag_name, attrs=attrs)
        if tag:
            content = tag.get("content") or tag.get("datetime") or tag.string
            if content:
                dt = _parse_date_string(str(content).strip())
                if dt:
                    return dt
    return None


def _parse_date_string(s: str) -> datetime | None:
    """Attempt to parse a date string in common formats."""
    from dateutil import parser as dateutil_parser

    try:
        return dateutil_parser.parse(s, fuzzy=True)
    except (ValueError, OverflowError):
        return None


def infer_year_from_url(url: str) -> int | None:
    """Try to infer a year >= 2026 from the URL path."""
    match = re.search(r"/(\d{4})/", url)
    if match:
        year = int(match.group(1))
        if year >= 2026:
            return year
    return None


def passes_freshness_check(published_at: datetime | None, url: str, min_date_str: str) -> bool:
    """Check whether a document passes the data freshness filter.

    Rules:
    - If published_at is known and >= min_date, pass.
    - If published_at is known and < min_date, fail.
    - If published_at is unknown, try to infer year from URL.
    - If still unknown, fail (discard).
    """
    from datetime import date

    min_date = datetime.strptime(min_date_str, "%Y-%m-%d").date()

    if published_at:
        pub_date = published_at.date() if isinstance(published_at, datetime) else published_at
        return pub_date >= min_date

    # Try URL inference
    year = infer_year_from_url(url)
    if year and year >= min_date.year:
        return True

    return False
